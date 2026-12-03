"""我的对接列表：字段、过滤、分页、排序。"""
from __future__ import annotations

import uuid
from datetime import datetime

from tests.support import (
    FIXED_NOW,
    auth_header,
    set_request_status,
    submit,
)

LIST_URL = "/api/mini/me/connect-requests"


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def get_list(client, world, query: str = ""):
    return client.get(
        LIST_URL + query,
        headers=auth_header(world.token),
    )


def test_list_returns_public_item_fields(client, world):
    created = submit(client, world).json()
    response = get_list(client, world)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "page", "page_size", "total", "has_more"}
    assert body["page"] == 1
    assert body["page_size"] == 20
    assert body["total"] == 1
    assert body["has_more"] is False
    item = body["items"][0]
    assert set(item) == {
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
    assert item["id"] == created["id"]
    assert item["status"] == "submitted"
    assert item["expected_way"] == "online"
    assert item["resource"] == {
        "id": str(world.published_resource_id),
        "title": "精密零部件供应链协同",
    }
    assert item["counterpart_org"] == {
        "id": str(world.owner_org_id),
        "short_name": "远山智造",
    }
    assert item["staff_note_public"] is None
    assert parse_dt(item["submitted_at"]) == FIXED_NOW
    assert "lead_sync" not in item


def test_list_shows_staff_note_and_status(client, world, session_factory, clock):
    request_id = submit(client, world).json()["id"]
    set_request_status(
        session_factory,
        uuid.UUID(request_id),
        "following",
        staff_note="已安排客户经理本周跟进",
    )
    item = get_list(client, world).json()["items"][0]
    assert item["status"] == "following"
    assert item["staff_note_public"] == "已安排客户经理本周跟进"


def test_list_only_returns_current_user_requests(client, world):
    assert submit(client, world, world.published_resource_id, token=world.other_token).status_code == 201
    assert get_list(client, world).json()["total"] == 0
    assert submit(client, world).status_code == 201
    assert get_list(client, world).json()["total"] == 1


def test_status_filter_accepts_repeated_and_comma_values(client, world, session_factory):
    first = submit(client, world, world.extra_resource_ids[0]).json()["id"]
    second = submit(client, world, world.extra_resource_ids[1]).json()["id"]
    third = submit(client, world, world.extra_resource_ids[2]).json()["id"]
    set_request_status(session_factory, uuid.UUID(first), "following")
    set_request_status(session_factory, uuid.UUID(second), "connected")

    repeated = get_list(client, world, "?status=following&status=connected").json()
    assert {item["id"] for item in repeated["items"]} == {first, second}
    assert repeated["total"] == 2

    comma = get_list(client, world, "?status=submitted,connected").json()
    assert {item["id"] for item in comma["items"]} == {second, third}

    empty = get_list(client, world, "?status=withdrawn").json()
    assert empty["items"] == []
    assert empty["total"] == 0


def test_invalid_status_filter_returns_422(client, world):
    response = get_list(client, world, "?status=unknown")
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "INVALID_STATUS_FILTER"
    assert set(body["details"]["allowed"]) == {
        "submitted",
        "following",
        "connected",
        "closed",
        "withdrawn",
    }


def test_list_orders_by_submitted_at_desc(client, world, clock):
    first = submit(client, world, world.extra_resource_ids[0]).json()["id"]
    clock.advance(minutes=5)
    second = submit(client, world, world.extra_resource_ids[1]).json()["id"]
    clock.advance(minutes=5)
    third = submit(client, world, world.extra_resource_ids[2]).json()["id"]
    items = get_list(client, world).json()["items"]
    assert [item["id"] for item in items] == [third, second, first]


def test_pagination_metadata_and_has_more(client, world, clock):
    created = []
    for index in range(3):
        created.append(submit(client, world, world.extra_resource_ids[index]).json()["id"])
        clock.advance(minutes=1)
    page_one = get_list(client, world, "?page=1&page_size=2").json()
    assert page_one["page"] == 1
    assert page_one["page_size"] == 2
    assert page_one["total"] == 3
    assert page_one["has_more"] is True
    assert [item["id"] for item in page_one["items"]] == [created[2], created[1]]
    page_two = get_list(client, world, "?page=2&page_size=2").json()
    assert page_two["has_more"] is False
    assert [item["id"] for item in page_two["items"]] == [created[0]]
    empty = get_list(client, world, "?page=3&page_size=2").json()
    assert empty["items"] == []
    assert empty["total"] == 3


def test_page_size_above_limit_returns_422(client, world):
    response = get_list(client, world, "?page_size=51")
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_PAGE_SIZE"
    assert response.json()["details"]["max"] == 50


def test_invalid_page_returns_422(client, world):
    response = get_list(client, world, "?page=0")
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"

