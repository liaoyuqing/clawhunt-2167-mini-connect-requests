"""提交对接意向：成功路径、入参校验、线索桩与 outbox 证据。"""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest

from app.services.leads import LeadSyncError
from tests.support import (
    DEFAULT_INTENT,
    FIXED_NOW,
    SITE_ID,
    auth_header,
    load_events,
    load_request,
    load_requests,
    submit,
    submit_payload,
)


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_create_returns_public_payload(client, world):
    response = submit(client, world)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "submitted"
    assert body["expected_way"] == "online"
    assert body["intent"] == DEFAULT_INTENT
    assert body["resource"] == {
        "id": str(world.published_resource_id),
        "title": "精密零部件供应链协同",
    }
    assert body["counterpart_org"] == {
        "id": str(world.owner_org_id),
        "short_name": "远山智造",
    }
    assert body["staff_note_public"] is None
    assert body["lead_sync"] == "synced"
    assert parse_dt(body["submitted_at"]) == FIXED_NOW
    assert parse_dt(body["status_changed_at"]) == FIXED_NOW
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
        "lead_sync",
    }


def test_create_persists_request_with_tenant_columns(client, world, session_factory):
    body = submit(client, world).json()
    row = load_request(session_factory, uuid.UUID(body["id"]))
    assert row is not None
    assert row.org_id == world.requester_org_id
    assert row.site_id == SITE_ID
    assert row.resource_org_id == world.owner_org_id
    assert row.requester_user_id == world.user_id
    assert row.created_by == world.user_id
    assert row.status == "submitted"
    assert row.deleted_at is None
    assert row.lead_id == "LEAD-STUB-000001"


def test_create_calls_lead_stub_once_with_reference_data(
    client, world, lead_client, session_factory
):
    body = submit(client, world, way="offline").json()
    assert len(lead_client.calls) == 1
    draft = lead_client.calls[0]
    assert draft.connect_request_id == body["id"]
    assert draft.resource_id == str(world.published_resource_id)
    assert draft.resource_title == "精密零部件供应链协同"
    assert draft.requester_user_id == str(world.user_id)
    assert draft.requester_org_id == str(world.requester_org_id)
    assert draft.resource_org_id == str(world.owner_org_id)
    assert draft.expected_way == "offline"
    assert draft.intent == DEFAULT_INTENT


def test_create_writes_connect_requested_outbox_event(
    client, world, session_factory, lead_client
):
    body = submit(client, world).json()
    events = load_events(session_factory)
    assert len(events) == 1
    event = events[0]
    assert event.event_type == "resource.connect_requested"
    assert event.aggregate_type == "connect_request"
    assert str(event.aggregate_id) == body["id"]
    assert event.org_id == world.requester_org_id
    assert event.site_id == SITE_ID
    assert event.published_at is not None
    payload = event.payload
    assert payload["event_type"] == "resource.connect_requested"
    assert payload["data"]["connect_request_id"] == body["id"]
    assert payload["data"]["resource_id"] == str(world.published_resource_id)
    assert payload["data"]["requester_org_id"] == str(world.requester_org_id)
    assert payload["data"]["resource_org_id"] == str(world.owner_org_id)
    assert payload["data"]["status"] == "submitted"


class FailingLeadClient:
    def __init__(self) -> None:
        self.calls = []

    def create_lead(self, draft):
        self.calls.append(draft)
        raise LeadSyncError("lead service down")


def test_lead_failure_keeps_request_and_queues_event(client, app, world, session_factory):
    failing = FailingLeadClient()
    app.state.lead_client = failing
    response = submit(client, world)
    assert response.status_code == 201
    body = response.json()
    assert body["lead_sync"] == "queued"
    row = load_request(session_factory, uuid.UUID(body["id"]))
    assert row is not None and row.lead_id is None
    events = load_events(session_factory)
    assert len(events) == 1
    assert events[0].published_at is None
    assert events[0].attempts == 1
    assert "lead service down" in (events[0].last_error or "")
    assert len(failing.calls) == 1


@pytest.mark.parametrize("intent", ["短" * 9, "对" * 301, ""])
def test_intent_length_out_of_range_is_rejected(client, world, intent, session_factory):
    response = submit(client, world, intent=intent)
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert load_requests(session_factory) == []


@pytest.mark.parametrize("intent", ["对" * 10, "对" * 300])
def test_intent_length_boundaries_are_accepted(client, world, intent):
    response = submit(client, world, intent=intent)
    assert response.status_code == 201
    assert response.json()["intent"] == intent


def test_intent_is_stripped_before_length_check(client, world):
    response = submit(client, world, intent="    " + "对" * 10 + "   ")
    assert response.status_code == 201
    assert response.json()["intent"] == "对" * 10


def test_invalid_expected_way_is_rejected(client, world):
    response = submit(client, world, way="video")
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_contact_field_in_body_is_rejected_without_echo(client, world):
    payload = submit_payload()
    payload["mobile"] = "13812345678"
    response = client.post(
        "/api/mini/resources/" + str(world.published_resource_id) + "/connect-requests",
        json=payload,
        headers=auth_header(world.token),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "13812345678" not in response.text


def test_unknown_resource_returns_404(client, world, lead_client, session_factory):
    response = submit(client, world, uuid.uuid4())
    assert response.status_code == 404
    assert response.json()["code"] == "RESOURCE_NOT_FOUND"
    assert load_requests(session_factory) == []
    assert lead_client.calls == []
    assert load_events(session_factory) == []


@pytest.mark.parametrize("attribute", ["draft_resource_id", "archived_resource_id", "deleted_resource_id"])
def test_unpublished_resource_returns_404(client, world, attribute):
    response = submit(client, world, getattr(world, attribute))
    assert response.status_code == 404
    assert response.json()["code"] == "RESOURCE_NOT_FOUND"


def test_malformed_resource_id_returns_validation_error(client, world):
    response = client.post(
        "/api/mini/resources/not-a-uuid/connect-requests",
        json=submit_payload(),
        headers=auth_header(world.token),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"

