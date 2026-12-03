"""登录态校验：401 分支逐条覆盖。"""
from __future__ import annotations

import uuid

from tests.support import (
    FIXED_NOW,
    SECRET,
    auth_header,
    load_requests,
    submit,
    submit_payload,
)


def test_missing_authorization_header(client, world):
    response = client.get("/api/mini/me/connect-requests")
    assert response.status_code == 401
    assert response.json()["code"] == "MISSING_TOKEN"


def test_non_bearer_scheme_is_rejected(client, world):
    response = client.get(
        "/api/mini/me/connect-requests",
        headers={"Authorization": "Basic " + world.token},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "MISSING_TOKEN"


def test_garbage_token_is_rejected(client, world):
    response = client.get(
        "/api/mini/me/connect-requests",
        headers={"Authorization": "Bearer not-a-token"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "INVALID_TOKEN"


def test_tampered_signature_is_rejected(client, world):
    body, _, signature = world.token.partition(".")
    replacement = "A" if signature[-1] != "A" else "B"
    tampered = body + "." + signature[:-1] + replacement
    response = client.get(
        "/api/mini/me/connect-requests",
        headers={"Authorization": "Bearer " + tampered},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "INVALID_TOKEN"


def test_expired_token_is_rejected(client, world, app):
    from app.auth import issue_token

    expired = issue_token(
        world.user_id,
        SECRET,
        ttl_seconds=-60,
        now=FIXED_NOW,
    )
    response = client.get(
        "/api/mini/me/connect-requests",
        headers=auth_header(expired),
    )
    assert response.status_code == 401
    assert response.json()["code"] == "TOKEN_EXPIRED"


def test_unknown_subject_is_rejected(client, world):
    from app.auth import issue_token

    token = issue_token(
        uuid.uuid4(), SECRET, ttl_seconds=3600, now=FIXED_NOW
    )
    response = client.post(
        "/api/mini/resources/" + str(world.published_resource_id) + "/connect-requests",
        json=submit_payload(),
        headers=auth_header(token),
    )
    assert response.status_code == 401
    assert response.json()["code"] == "USER_NOT_FOUND"


def test_disabled_user_is_rejected(client, world, session_factory):
    from sqlalchemy import select

    from app.models import MiniUser

    with session_factory() as session:
        user = session.get(MiniUser, world.user_id)
        user.is_active = False
        session.commit()
    response = client.get(
        "/api/mini/me/connect-requests",
        headers=auth_header(world.token),
    )
    assert response.status_code == 401
    assert response.json()["code"] == "USER_DISABLED"


def test_valid_token_can_read_empty_list(client, world):
    response = client.get(
        "/api/mini/me/connect-requests",
        headers=auth_header(world.token),
    )
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_missing_token_does_not_create_anything(client, world, session_factory, lead_client):
    response = client.post(
        "/api/mini/resources/" + str(world.published_resource_id) + "/connect-requests",
        json=submit_payload(),
    )
    assert response.status_code == 401
    assert load_requests(session_factory) == []
    assert lead_client.calls == []

