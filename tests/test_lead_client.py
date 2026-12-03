"""线索服务客户端：HTTP 契约与失败分支。"""
from __future__ import annotations

import json

import httpx
import pytest

from app.services.leads import (
    HttpLeadClient,
    LeadDraft,
    LeadSyncError,
    RecordingStubLeadClient,
)
from tests.support import FIXED_NOW

BASE_URL = "http://lead-service.invalid"


def make_draft(**overrides) -> LeadDraft:
    data = {
        "connect_request_id": "cr-1",
        "resource_id": "res-1",
        "resource_title": "精密零部件供应链协同",
        "requester_user_id": "user-1",
        "requester_org_id": "org-1",
        "resource_org_id": "org-2",
        "expected_way": "online",
        "intent": "希望对接合作细节",
        "submitted_at": FIXED_NOW,
    }
    data.update(overrides)
    return LeadDraft(**data)


def client_with(handler) -> HttpLeadClient:
    transport = httpx.MockTransport(handler)
    return HttpLeadClient(BASE_URL, client=httpx.Client(transport=transport))


def test_create_lead_posts_expected_request():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["json"] = json.loads(request.content)
        return httpx.Response(201, json={"lead_id": "LEAD-9"})

    lead_id = client_with(handler).create_lead(make_draft())
    assert lead_id == "LEAD-9"
    assert captured["method"] == "POST"
    assert captured["url"] == BASE_URL + "/internal/v1/leads"
    assert captured["headers"]["idempotency-key"] == "cr-1"
    body = captured["json"]
    assert body["connect_request_id"] == "cr-1"
    assert body["resource_org_id"] == "org-2"
    assert body["expected_way"] == "online"
    assert body["submitted_at"] == FIXED_NOW.isoformat()


def test_non_2xx_raises_lead_sync_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "busy"})

    with pytest.raises(LeadSyncError) as excinfo:
        client_with(handler).create_lead(make_draft())
    assert "503" in str(excinfo.value)


def test_non_json_body_raises_lead_sync_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    with pytest.raises(LeadSyncError):
        client_with(handler).create_lead(make_draft())


def test_missing_lead_id_raises_lead_sync_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    with pytest.raises(LeadSyncError):
        client_with(handler).create_lead(make_draft())


def test_transport_error_raises_lead_sync_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(LeadSyncError):
        client_with(handler).create_lead(make_draft())


def test_recording_stub_is_deterministic():
    stub = RecordingStubLeadClient()
    first = stub.create_lead(make_draft())
    second = stub.create_lead(make_draft(connect_request_id="cr-2"))
    assert first == "LEAD-STUB-000001"
    assert second == "LEAD-STUB-000002"
    assert [call.connect_request_id for call in stub.calls] == ["cr-1", "cr-2"]

