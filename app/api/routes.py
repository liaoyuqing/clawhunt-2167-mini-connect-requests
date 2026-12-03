"""会员端对接意向接口。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from ..auth import AuthUser, get_current_user
from ..deps import get_session
from ..errors import ApiError
from ..models import ConnectRequestStatus, ExpectedWay
from ..schemas import (
    ConnectRequestCreate,
    ConnectRequestCreated,
    ConnectRequestOut,
    ConnectRequestPage,
    CounterpartOrgBrief,
    ResourceBrief,
)
from ..services.connect_requests import (
    ConnectRequestView,
    list_my_connect_requests,
    submit_connect_request,
    withdraw_connect_request,
)
from ..services.text_guard import redact_contact

router = APIRouter(prefix="/api/mini", tags=["mini-connect-requests"])


def _serialize(view: ConnectRequestView, *, include_lead_sync: bool = False):
    row = view.row
    data = {
        "id": row.id,
        "status": ConnectRequestStatus(row.status),
        "expected_way": ExpectedWay(row.expected_way),
        "intent": redact_contact(row.intent) or "",
        "resource": ResourceBrief(
            id=view.resource.id,
            title=redact_contact(view.resource.title) or "",
        ),
        "counterpart_org": CounterpartOrgBrief(
            id=view.organization.id,
            short_name=redact_contact(view.organization.short_name) or "",
        ),
        "submitted_at": row.submitted_at,
        "status_changed_at": row.status_changed_at,
        "staff_note_public": redact_contact(row.staff_note_public),
    }
    if include_lead_sync:
        return ConnectRequestCreated(**data, lead_sync=view.lead_sync or "queued")
    return ConnectRequestOut(**data)


def _parse_status_filter(raw: list[str] | None) -> list[ConnectRequestStatus]:
    if not raw:
        return []
    tokens: list[str] = []
    for item in raw:
        tokens.extend(part.strip() for part in item.split(",") if part.strip())
    parsed: list[ConnectRequestStatus] = []
    for token in tokens:
        try:
            parsed.append(ConnectRequestStatus(token))
        except ValueError as exc:
            raise ApiError(
                422,
                "INVALID_STATUS_FILTER",
                "状态过滤值不合法",
                details={"allowed": [item.value for item in ConnectRequestStatus]},
            ) from exc
    return parsed


@router.post(
    "/resources/{resource_id}/connect-requests",
    response_model=ConnectRequestCreated,
    status_code=201,
)
def create_connect_request(
    resource_id: uuid.UUID,
    payload: ConnectRequestCreate,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> ConnectRequestCreated:
    state = request.app.state
    view = submit_connect_request(
        session,
        user=user,
        resource_id=resource_id,
        payload=payload,
        settings=state.settings,
        lead_client=state.lead_client,
        safety=state.safety,
        now=state.clock(),
    )
    return _serialize(view, include_lead_sync=True)


@router.get("/me/connect-requests", response_model=ConnectRequestPage)
def list_connect_requests(
    request: Request,
    status: list[str] | None = Query(
        default=None, description="状态过滤，可重复传参或逗号分隔"
    ),
    page: int = Query(default=1, ge=1),
    page_size: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> ConnectRequestPage:
    state = request.app.state
    statuses = _parse_status_filter(status)
    size = page_size or state.settings.page_size_default
    if size > state.settings.page_size_max:
        raise ApiError(
            422,
            "INVALID_PAGE_SIZE",
            "page_size 超出上限",
            details={"max": state.settings.page_size_max},
        )
    views, total = list_my_connect_requests(
        session,
        user=user,
        statuses=statuses,
        page=page,
        page_size=size,
    )
    return ConnectRequestPage(
        items=[_serialize(view) for view in views],
        page=page,
        page_size=size,
        total=total,
        has_more=page * size < total,
    )


@router.post("/me/connect-requests/{request_id}/withdraw", response_model=ConnectRequestOut)
def withdraw(
    request_id: uuid.UUID,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> ConnectRequestOut:
    view = withdraw_connect_request(
        session,
        user=user,
        request_id=request_id,
        now=request.app.state.clock(),
    )
    return _serialize(view)

