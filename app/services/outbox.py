"""事务性 outbox：事件与业务写入同一事务，供异步投递重试。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..models import OutboxEvent

EVENT_CONNECT_REQUESTED = "resource.connect_requested"
EVENT_CONNECT_WITHDRAWN = "resource.connect_request_withdrawn"
AGGREGATE_CONNECT_REQUEST = "connect_request"


def record_event(
    session: Session,
    *,
    event_type: str,
    aggregate_id: uuid.UUID,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    occurred_at: datetime,
    created_by: uuid.UUID | None,
    data: dict[str, Any],
) -> OutboxEvent:
    event_id = uuid.uuid4()
    payload: dict[str, Any] = {
        "event_id": str(event_id),
        "event_type": event_type,
        "occurred_at": occurred_at.isoformat(),
        "data": data,
    }
    event = OutboxEvent(
        id=event_id,
        org_id=org_id,
        site_id=site_id,
        event_type=event_type,
        aggregate_type=AGGREGATE_CONNECT_REQUEST,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=occurred_at,
        published_at=None,
        attempts=0,
        created_by=created_by,
        created_at=occurred_at,
        updated_at=occurred_at,
    )
    session.add(event)
    return event

