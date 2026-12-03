"""撤回对接意向：状态机、归属校验、outbox 事件。"""
from __future__ import annotations

import uuid

import pytest

from tests.support import (
    auth_header,
    load_events,
    load_request,
    set_request_status,
    submit,
)


def withdraw(client, world, request_id: str, token: str | None = None):
    return client.post(
        "/api/mini/me/connect-requests/" + request_id + "/withdraw",
        headers=auth_header(token or world.token),
    )


def test_withdraw_returns_public_payload(client, world, session_factory):
    created = submit(client, world).json()
    response = withdraw(client, world, created["id"])
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "id",
        "status",
        "expected_way",
        "intent",
        "resource",
        "counterpart_org",
        "submitted_at",
        "status_changed_at",
        "staff_note_public",
    }
    assert body["id"] == created["id"]
    assert body["status"] == "withdrawn"
    row = load_request(session_factory, uuid.UUID(created["id"]))
    assert row is not None
    assert row.status == "withdrawn"
    assert row.withdrawn_at is not None


def test_withdraw_writes_outbox_event(client, world, session_factory):
    request_id = submit(client, world).json()["id"]
    assert withdraw(client, world, request_id).status_code == 200
    events = load_events(session_factory)
    assert sorted(event.event_type for event in events) == [
        "resource.connect_request_withdrawn",
        "resource.connect_requested",
    ]
    event = next(item for item in events if item.event_type == "resource.connect_request_withdrawn")
    assert str(event.aggregate_id) == request_id
    # 撤回事件与业务写入同事务落库，由异步投递器消费；本单不实现调度器
    assert event.published_at is None
    assert event.attempts == 0
    assert event.payload["data"]["connect_request_id"] == request_id
    assert event.payload["data"]["previous_status"] == "submitted"
    assert event.payload["data"]["status"] == "withdrawn"


def test_withdraw_twice_returns_409(client, world):
    request_id = submit(client, world).json()["id"]
    assert withdraw(client, world, request_id).status_code == 200
    second = withdraw(client, world, request_id)
    assert second.status_code == 409
    assert second.json()["code"] == "INVALID_STATE_TRANSITION"
    assert second.json()["details"]["status"] == "withdrawn"


@pytest.mark.parametrize("status", ["connected", "closed"])
def test_withdraw_finished_status_returns_409(client, world, session_factory, status):
    request_id = submit(client, world).json()["id"]
    set_request_status(session_factory, uuid.UUID(request_id), status)
    response = withdraw(client, world, request_id)
    assert response.status_code == 409
    assert response.json()["code"] == "INVALID_STATE_TRANSITION"
    row = load_request(session_factory, uuid.UUID(request_id))
    assert row is not None and row.status == status


def test_withdraw_other_users_request_returns_404(client, world, session_factory):
    request_id = submit(client, world).json()["id"]
    response = withdraw(client, world, request_id, token=world.other_token)
    assert response.status_code == 404
    assert response.json()["code"] == "CONNECT_REQUEST_NOT_FOUND"
    row = load_request(session_factory, uuid.UUID(request_id))
    assert row is not None and row.status == "submitted"


def test_withdraw_unknown_request_returns_404(client, world):
    response = withdraw(client, world, str(uuid.uuid4()))
    assert response.status_code == 404
    assert response.json()["code"] == "CONNECT_REQUEST_NOT_FOUND"


def test_withdraw_malformed_id_returns_422(client, world):
    response = withdraw(client, world, "not-a-uuid")
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_withdrawn_request_is_visible_in_list(client, world):
    request_id = submit(client, world).json()["id"]
    assert withdraw(client, world, request_id).status_code == 200
    body = client.get(
        "/api/mini/me/connect-requests?status=withdrawn",
        headers=auth_header(world.token),
    ).json()
    assert body["total"] == 1
    assert body["items"][0]["status"] == "withdrawn"


def test_can_submit_again_after_withdraw(client, world):
    first = submit(client, world).json()["id"]
    assert withdraw(client, world, first).status_code == 200
    again = submit(client, world)
    assert again.status_code == 201
    assert again.json()["id"] != first
    total = client.get(
        "/api/mini/me/connect-requests",
        headers=auth_header(world.token),
    ).json()["total"]
    assert total == 2


