"""测试辅助：常量、可控时钟、种子数据与数据库读取。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.auth import issue_token
from app.config import Settings
from app.models import ConnectRequest, MiniUser, Organization, OutboxEvent, Resource, ResourceStatus

FIXED_NOW = datetime(2026, 11, 20, 2, 0, 0, tzinfo=timezone.utc)
SITE_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SECRET = "test-secret-not-for-production"
DEFAULT_INTENT = (
    "希望与贵司在供应链数字化与产能协同方面开展对接，计划安排一次线上沟通，"
    "了解合作方式与排期。"
)


class FakeClock:
    """可控时钟：固定起点，支持按天推进，用于验证每日额度。"""

    def __init__(self, now: datetime = FIXED_NOW) -> None:
        self._now = now

    def __call__(self) -> datetime:
        return self._now

    def advance(self, **kwargs: float) -> datetime:
        self._now = self._now + timedelta(**kwargs)
        return self._now

    def set(self, value: datetime) -> None:
        self._now = value


@dataclass
class World:
    requester_org_id: uuid.UUID
    owner_org_id: uuid.UUID
    third_org_id: uuid.UUID
    user_id: uuid.UUID
    other_user_id: uuid.UUID
    token: str
    other_token: str
    own_resource_id: uuid.UUID
    own_draft_resource_id: uuid.UUID
    published_resource_id: uuid.UUID
    draft_resource_id: uuid.UUID
    archived_resource_id: uuid.UUID
    deleted_resource_id: uuid.UUID
    third_resource_id: uuid.UUID
    extra_resource_ids: list[uuid.UUID]


def _resource(
    org_id: uuid.UUID,
    title: str,
    status: str = ResourceStatus.PUBLISHED.value,
    *,
    deleted: bool = False,
) -> Resource:
    return Resource(
        org_id=org_id,
        site_id=SITE_ID,
        title=title,
        summary="",
        category="service",
        status=status,
        published_at=FIXED_NOW if status == ResourceStatus.PUBLISHED.value else None,
        deleted_at=FIXED_NOW if deleted else None,
    )


def seed_world(session_factory: Any, settings: Settings) -> World:
    with session_factory() as session:
        requester_org = Organization(short_name="青禾科技", full_name="青禾科技有限公司")
        owner_org = Organization(short_name="远山智造", full_name="远山智造集团有限公司")
        third_org = Organization(short_name="汐岸文创", full_name="汐岸文创工作室")
        session.add_all([requester_org, owner_org, third_org])
        session.flush()

        user = MiniUser(
            org_id=requester_org.id,
            site_id=SITE_ID,
            display_name="林一",
            employee_no="E1001",
        )
        other_user = MiniUser(
            org_id=third_org.id,
            site_id=SITE_ID,
            display_name="周舟",
            employee_no="E2001",
        )
        session.add_all([user, other_user])
        session.flush()

        own_published = _resource(requester_org.id, "青禾自营供应链服务")
        own_draft = _resource(requester_org.id, "青禾内部资源草稿", status=ResourceStatus.DRAFT.value)
        published = _resource(owner_org.id, "精密零部件供应链协同")
        draft = _resource(owner_org.id, "储能项目联合投标草稿", status=ResourceStatus.DRAFT.value)
        archived = _resource(owner_org.id, "已下架的老旧资源", status=ResourceStatus.ARCHIVED.value)
        deleted = _resource(owner_org.id, "已删除的资源", deleted=True)
        third = _resource(third_org.id, "文创联名开发")
        extras = [
            _resource(owner_org.id, "产业协同资源 " + str(index).zfill(2))
            for index in range(1, 13)
        ]
        session.add_all(
            [own_published, own_draft, published, draft, archived, deleted, third] + extras
        )
        session.commit()

        token = issue_token(
            user.id, settings.token_secret, ttl_seconds=30 * 24 * 3600, now=FIXED_NOW
        )
        other_token = issue_token(
            other_user.id, settings.token_secret, ttl_seconds=30 * 24 * 3600, now=FIXED_NOW
        )
        return World(
            requester_org_id=requester_org.id,
            owner_org_id=owner_org.id,
            third_org_id=third_org.id,
            user_id=user.id,
            other_user_id=other_user.id,
            token=token,
            other_token=other_token,
            own_resource_id=own_published.id,
            own_draft_resource_id=own_draft.id,
            published_resource_id=published.id,
            draft_resource_id=draft.id,
            archived_resource_id=archived.id,
            deleted_resource_id=deleted.id,
            third_resource_id=third.id,
            extra_resource_ids=[item.id for item in extras],
        )


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token}


def submit_payload(intent: str | None = None, way: str = "online") -> dict[str, str]:
    return {"intent": intent if intent is not None else DEFAULT_INTENT, "expected_way": way}


def submit(
    client: TestClient,
    world: World,
    resource_id: uuid.UUID | None = None,
    *,
    token: str | None = None,
    intent: str | None = None,
    way: str = "online",
):
    target = resource_id if resource_id is not None else world.published_resource_id
    return client.post(
        "/api/mini/resources/" + str(target) + "/connect-requests",
        json=submit_payload(intent, way),
        headers=auth_header(token or world.token),
    )


def load_requests(session_factory: Any) -> list[ConnectRequest]:
    with session_factory() as session:
        statement = select(ConnectRequest).order_by(
            ConnectRequest.created_at, ConnectRequest.id
        )
        return list(session.scalars(statement))


def load_request(session_factory: Any, request_id: uuid.UUID) -> ConnectRequest | None:
    with session_factory() as session:
        return session.get(ConnectRequest, request_id)


def load_events(session_factory: Any, event_type: str | None = None) -> list[OutboxEvent]:
    with session_factory() as session:
        statement = select(OutboxEvent).order_by(OutboxEvent.occurred_at, OutboxEvent.id)
        if event_type is not None:
            statement = statement.where(OutboxEvent.event_type == event_type)
        return list(session.scalars(statement))


def set_request_status(
    session_factory: Any,
    request_id: uuid.UUID,
    status_value: str,
    *,
    staff_note: str | None = None,
) -> None:
    with session_factory() as session:
        row = session.get(ConnectRequest, request_id)
        assert row is not None
        row.status = status_value
        if staff_note is not None:
            row.staff_note_public = staff_note
        session.commit()


def count_requests(session_factory: Any) -> int:
    with session_factory() as session:
        return int(session.scalar(select(func.count()).select_from(ConnectRequest)) or 0)

