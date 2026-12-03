"""对外契约：响应字段白名单，联系方式零泄漏（AC2 证据）。"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime

from app.models import ConnectRequest, Resource
from app.services.text_guard import CONTACT_PATTERNS
from tests.support import auth_header, set_request_status, submit, submit_payload

UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
CONTACT_KEY_TOKENS = (
    "phone",
    "mobile",
    "tel",
    "email",
    "wechat",
    "weixin",
    "contact",
    "qq",
    "wx",
)

ITEM_KEYS = {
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
PAGE_KEYS = {"items", "page", "page_size", "total", "has_more"}
ERROR_KEYS = {"code", "message", "details"}


def collect_keys(node, sink: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            sink.append(str(key))
            collect_keys(value, sink)
    elif isinstance(node, list):
        for item in node:
            collect_keys(item, sink)


def assert_no_contact_keys(payload) -> None:
    keys: list[str] = []
    collect_keys(payload, keys)
    leaked = [key for key in keys if any(token in key.lower() for token in CONTACT_KEY_TOKENS)]
    assert leaked == [], leaked


def assert_no_contact_text(payload) -> None:
    text = UUID_RE.sub("<uuid>", json.dumps(payload, ensure_ascii=False))
    hits = [name for name, pattern in CONTACT_PATTERNS if pattern.search(text)]
    assert hits == [], hits


def test_create_response_has_no_contact_fields(client, world):
    response = submit(client, world)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == ITEM_KEYS | {"lead_sync"}
    assert_no_contact_keys(body)
    assert_no_contact_text(body)


def test_list_response_has_no_contact_fields(client, world):
    assert submit(client, world).status_code == 201
    body = client.get(
        "/api/mini/me/connect-requests",
        headers=auth_header(world.token),
    ).json()
    assert set(body) == PAGE_KEYS
    assert set(body["items"][0]) == ITEM_KEYS
    assert_no_contact_keys(body)
    assert_no_contact_text(body)


def test_withdraw_response_has_no_contact_fields(client, world):
    request_id = submit(client, world).json()["id"]
    body = client.post(
        "/api/mini/me/connect-requests/" + request_id + "/withdraw",
        headers=auth_header(world.token),
    ).json()
    assert set(body) == ITEM_KEYS
    assert_no_contact_keys(body)
    assert_no_contact_text(body)


def test_error_responses_have_no_contact_fields(client, world, clock):
    responses = []
    responses.append(client.get("/api/mini/me/connect-requests"))
    responses.append(submit(client, world, uuid.uuid4()))
    responses.append(submit(client, world, world.own_resource_id))
    responses.append(submit(client, world, intent="请联系 13812345678 详聊对接细节。"))
    responses.append(submit(client, world, way="fax"))
    assert submit(client, world, world.extra_resource_ids[0]).status_code == 201
    responses.append(submit(client, world, world.extra_resource_ids[0]))
    for index in range(1, 10):
        assert submit(client, world, world.extra_resource_ids[index]).status_code == 201
    responses.append(submit(client, world, world.extra_resource_ids[10]))

    expected = [401, 404, 422, 422, 422, 409, 429]
    for response, status in zip(responses, expected):
        assert response.status_code == status, response.text
        body = response.json()
        assert set(body) <= ERROR_KEYS
        assert_no_contact_keys(body)
        assert_no_contact_text(body)


def test_validation_error_never_echoes_request_body(client, world):
    payload = {"intent": "请拨打 13812345678 与我联系对接。", "expected_way": "fax"}
    response = client.post(
        "/api/mini/resources/" + str(world.published_resource_id) + "/connect-requests",
        json=payload,
        headers=auth_header(world.token),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "13812345678" not in response.text
    assert "fax" not in response.text


def test_stored_contact_text_is_redacted_on_read(client, world, session_factory):
    request_id = submit(client, world).json()["id"]
    with session_factory() as session:
        resource = session.get(Resource, world.published_resource_id)
        assert resource is not None
        resource.title = "供应链协同（联系人 13812345678）"
        row = session.get(ConnectRequest, uuid.UUID(request_id))
        assert row is not None
        row.intent = "希望对接，电话 13812345678，邮箱 ops@example.com"
        row.staff_note_public = "客户经理 13800001111 已联系"
        session.commit()
    body = client.get(
        "/api/mini/me/connect-requests",
        headers=auth_header(world.token),
    ).json()
    item = body["items"][0]
    assert "13812345678" not in json.dumps(body, ensure_ascii=False)
    assert "13800001111" not in json.dumps(body, ensure_ascii=False)
    assert "ops@example.com" not in json.dumps(body, ensure_ascii=False)
    assert "[已隐藏]" in item["resource"]["title"]
    assert "[已隐藏]" in item["intent"]
    assert "[已隐藏]" in item["staff_note_public"]
    assert_no_contact_keys(body)
    assert_no_contact_text(body)


def test_status_fields_are_stable_enums(client, world, session_factory):
    request_id = submit(client, world).json()["id"]
    for status in ("following", "connected", "closed"):
        set_request_status(session_factory, uuid.UUID(request_id), status)
        item = client.get(
            "/api/mini/me/connect-requests",
            headers=auth_header(world.token),
        ).json()["items"][0]
        assert item["status"] == status
        datetime.fromisoformat(item["status_changed_at"].replace("Z", "+00:00"))

