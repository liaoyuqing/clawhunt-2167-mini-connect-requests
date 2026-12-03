"""对接意向业务逻辑：提交、我的列表、撤回。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import AuthUser
from ..config import Settings
from ..errors import ApiError
from ..models import (
    ACTIVE_STATUSES,
    WITHDRAWABLE_STATUSES,
    ConnectRequest,
    ConnectRequestStatus,
    Organization,
    Resource,
    ResourceStatus,
)
from ..schemas import ConnectRequestCreate
from . import outbox
from .leads import LeadClient, LeadDraft, LeadSyncError
from .text_guard import ContentSafety, detect_contact

LEAD_SYNCED = "synced"
LEAD_QUEUED = "queued"


@dataclass(frozen=True)
class ConnectRequestView:
    row: ConnectRequest
    resource: Resource
    organization: Organization
    lead_sync: str | None = None


def quota_window(now: datetime, offset_minutes: int) -> tuple[datetime, datetime]:
    """按配置时区计算“当天”的 UTC 起止时刻，左闭右开。"""
    local_zone = timezone(timedelta(minutes=offset_minutes))
    local_now = now.astimezone(local_zone)
    start_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start_local.astimezone(timezone.utc)
    return start_utc, (start_local + timedelta(days=1)).astimezone(timezone.utc)


def _load_published_resource(session: Session, resource_id: uuid.UUID) -> Resource:
    resource = session.get(Resource, resource_id)
    if resource is None or resource.deleted_at is not None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "资源不存在")
    if resource.status != ResourceStatus.PUBLISHED.value:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "资源不存在或未发布")
    return resource


def _find_active_request(
    session: Session, user_id: uuid.UUID, resource_id: uuid.UUID
) -> ConnectRequest | None:
    return session.scalar(
        select(ConnectRequest).where(
            ConnectRequest.requester_user_id == user_id,
            ConnectRequest.resource_id == resource_id,
            ConnectRequest.status.in_(ACTIVE_STATUSES),
            ConnectRequest.deleted_at.is_(None),
        )
    )


def _write_lead(
    session: Session,
    *,
    row: ConnectRequest,
    resource: Resource,
    user: AuthUser,
    event,
    lead_client: LeadClient,
    now: datetime,
) -> str:
    draft = LeadDraft(
        connect_request_id=str(row.id),
        resource_id=str(resource.id),
        resource_title=resource.title,
        requester_user_id=str(user.id),
        requester_org_id=str(user.org_id),
        resource_org_id=str(resource.org_id),
        expected_way=row.expected_way,
        intent=row.intent,
        submitted_at=row.submitted_at,
    )
    try:
        lead_id = lead_client.create_lead(draft)
    except LeadSyncError as exc:
        event.last_error = str(exc)[:500]
        event.attempts = event.attempts + 1
        session.commit()
        return LEAD_QUEUED
    row.lead_id = lead_id
    event.published_at = now
    event.attempts = event.attempts + 1
    session.commit()
    return LEAD_SYNCED


def submit_connect_request(
    session: Session,
    *,
    user: AuthUser,
    resource_id: uuid.UUID,
    payload: ConnectRequestCreate,
    settings: Settings,
    lead_client: LeadClient,
    safety: ContentSafety,
    now: datetime,
) -> ConnectRequestView:
    resource = _load_published_resource(session, resource_id)
    if resource.org_id == user.org_id:
        raise ApiError(422, "OWN_RESOURCE", "不能对本企业资源提交对接意向")
    if _find_active_request(session, user.id, resource.id) is not None:
        raise ApiError(
            409,
            "DUPLICATE_ACTIVE_REQUEST",
            "该资源已有进行中的对接意向",
            details={"resource_id": str(resource.id)},
        )
    window_start, window_end = quota_window(now, settings.quota_utc_offset_minutes)
    used = session.scalar(
        select(func.count())
        .select_from(ConnectRequest)
        .where(
            ConnectRequest.requester_user_id == user.id,
            ConnectRequest.deleted_at.is_(None),
            ConnectRequest.created_at >= window_start,
            ConnectRequest.created_at < window_end,
        )
    ) or 0
    if used >= settings.daily_submit_limit:
        retry_after = max(int((window_end - now).total_seconds()), 1)
        raise ApiError(
            429,
            "DAILY_LIMIT_EXCEEDED",
            "今日提交的对接意向已达上限",
            details={"limit": settings.daily_submit_limit, "used": used},
            headers={"Retry-After": str(retry_after)},
        )

    contact_kinds = detect_contact(payload.intent)
    if contact_kinds:
        raise ApiError(
            422,
            "INTENT_CONTACT_INFO",
            "对接诉求中不得包含联系方式，对接由员工撮合",
            details={"patterns": contact_kinds},
        )
    verdict = safety.check(payload.intent)
    if not verdict.safe:
        raise ApiError(
            422,
            "INTENT_CONTENT_UNSAFE",
            "对接诉求未通过内容安全检测",
            details={"policy": "content_safety"},
        )

    organization = session.get(Organization, resource.org_id)
    row = ConnectRequest(
        org_id=user.org_id,
        site_id=resource.site_id,
        resource_id=resource.id,
        resource_org_id=resource.org_id,
        requester_user_id=user.id,
        intent=payload.intent,
        expected_way=payload.expected_way.value,
        status=ConnectRequestStatus.SUBMITTED.value,
        staff_note_public=None,
        submitted_at=now,
        status_changed_at=now,
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ApiError(409, "DUPLICATE_ACTIVE_REQUEST", "该资源已有进行中的对接意向") from exc
    event = outbox.record_event(
        session,
        event_type=outbox.EVENT_CONNECT_REQUESTED,
        aggregate_id=row.id,
        org_id=user.org_id,
        site_id=resource.site_id,
        occurred_at=now,
        created_by=user.id,
        data={
            "connect_request_id": str(row.id),
            "resource_id": str(resource.id),
            "resource_title": resource.title,
            "requester_user_id": str(user.id),
            "requester_org_id": str(user.org_id),
            "resource_org_id": str(resource.org_id),
            "expected_way": row.expected_way,
            "status": row.status,
        },
    )
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ApiError(409, "DUPLICATE_ACTIVE_REQUEST", "该资源已有进行中的对接意向") from exc

    lead_sync = _write_lead(
        session,
        row=row,
        resource=resource,
        user=user,
        event=event,
        lead_client=lead_client,
        now=now,
    )
    return ConnectRequestView(
        row=row, resource=resource, organization=organization, lead_sync=lead_sync
    )


def withdraw_connect_request(
    session: Session,
    *,
    user: AuthUser,
    request_id: uuid.UUID,
    now: datetime,
) -> ConnectRequestView:
    row = session.scalar(
        select(ConnectRequest).where(
            ConnectRequest.id == request_id,
            ConnectRequest.requester_user_id == user.id,
            ConnectRequest.deleted_at.is_(None),
        )
    )
    if row is None:
        raise ApiError(404, "CONNECT_REQUEST_NOT_FOUND", "对接意向不存在")
    if row.status not in WITHDRAWABLE_STATUSES:
        raise ApiError(
            409,
            "INVALID_STATE_TRANSITION",
            "当前状态不可撤回",
            details={"status": row.status},
        )
    previous_status = row.status
    row.status = ConnectRequestStatus.WITHDRAWN.value
    row.withdrawn_at = now
    row.status_changed_at = now
    row.updated_at = now
    outbox.record_event(
        session,
        event_type=outbox.EVENT_CONNECT_WITHDRAWN,
        aggregate_id=row.id,
        org_id=row.org_id,
        site_id=row.site_id,
        occurred_at=now,
        created_by=user.id,
        data={
            "connect_request_id": str(row.id),
            "resource_id": str(row.resource_id),
            "previous_status": previous_status,
            "status": row.status,
        },
    )
    session.commit()
    resource = session.get(Resource, row.resource_id)
    organization = session.get(Organization, row.resource_org_id)
    return ConnectRequestView(row=row, resource=resource, organization=organization)


def list_my_connect_requests(
    session: Session,
    *,
    user: AuthUser,
    statuses: list[ConnectRequestStatus],
    page: int,
    page_size: int,
) -> tuple[list[ConnectRequestView], int]:
    filters = [
        ConnectRequest.requester_user_id == user.id,
        ConnectRequest.deleted_at.is_(None),
    ]
    if statuses:
        filters.append(ConnectRequest.status.in_([item.value for item in statuses]))
    total = session.scalar(
        select(func.count()).select_from(ConnectRequest).where(*filters)
    ) or 0
    statement = (
        select(ConnectRequest, Resource, Organization)
        .join(Resource, Resource.id == ConnectRequest.resource_id)
        .join(Organization, Organization.id == ConnectRequest.resource_org_id)
        .where(*filters)
        .order_by(ConnectRequest.submitted_at.desc(), ConnectRequest.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    views = [
        ConnectRequestView(row=row, resource=resource, organization=organization)
        for row, resource, organization in session.execute(statement).all()
    ]
    return views, total

