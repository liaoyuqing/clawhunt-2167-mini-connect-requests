"""每日额度：第 11 条 429、跨日重置、撤回仍计入。"""
from __future__ import annotations

from datetime import datetime, timezone

from tests.support import auth_header, load_requests, submit


def test_eleventh_submission_returns_429(client, world, lead_client, session_factory):
    for index in range(10):
        response = submit(client, world, world.extra_resource_ids[index])
        assert response.status_code == 201, (index, response.text)
    response = submit(client, world, world.extra_resource_ids[10])
    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "DAILY_LIMIT_EXCEEDED"
    assert body["details"] == {"limit": 10, "used": 10}
    assert int(response.headers["Retry-After"]) > 0
    assert int(response.headers["Retry-After"]) <= 24 * 3600
    assert len(load_requests(session_factory)) == 10
    assert len(lead_client.calls) == 10


def test_limit_resets_at_local_midnight(client, world, clock):
    for index in range(10):
        assert submit(client, world, world.extra_resource_ids[index]).status_code == 201
    target = world.extra_resource_ids[10]
    clock.set(datetime(2026, 11, 20, 15, 59, 59, tzinfo=timezone.utc))
    assert submit(client, world, target).status_code == 429
    clock.set(datetime(2026, 11, 20, 16, 0, 0, tzinfo=timezone.utc))
    assert submit(client, world, target).status_code == 201


def test_withdrawn_requests_still_count_toward_quota(client, world):
    first = submit(client, world, world.extra_resource_ids[0]).json()["id"]
    withdrawn = client.post(
        "/api/mini/me/connect-requests/" + first + "/withdraw",
        headers=auth_header(world.token),
    )
    assert withdrawn.status_code == 200
    for index in range(1, 10):
        assert submit(client, world, world.extra_resource_ids[index]).status_code == 201
    response = submit(client, world, world.extra_resource_ids[10])
    assert response.status_code == 429
    assert response.json()["details"]["used"] == 10


def test_quota_is_per_user(client, world):
    for index in range(10):
        assert submit(client, world, world.extra_resource_ids[index]).status_code == 201
    assert submit(client, world, world.extra_resource_ids[10]).status_code == 429
    other = submit(client, world, world.extra_resource_ids[10], token=world.other_token)
    assert other.status_code == 201


def test_quota_boundary_is_left_closed_right_open(client, world, clock):
    # 窗口起点 00:00（UTC+8）为 16:00 UTC 前一日；验证起点当天第 10 条仍可用
    clock.set(datetime(2026, 11, 19, 16, 0, 0, tzinfo=timezone.utc))
    for index in range(10):
        assert submit(client, world, world.extra_resource_ids[index]).status_code == 201
    assert submit(client, world, world.extra_resource_ids[10]).status_code == 429


