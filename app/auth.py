"""会员端登录态：HMAC-SHA256 签名的短期令牌。

令牌由小程序登录流程签发，只携带用户 id；用户所属企业从数据库读取，
避免客户端伪造 org_id。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .deps import get_session
from .errors import ApiError
from .models import MiniUser


@dataclass(frozen=True)
class AuthUser:
    id: uuid.UUID
    org_id: uuid.UUID
    display_name: str


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def issue_token(
    user_id: uuid.UUID,
    secret: str,
    *,
    ttl_seconds: int,
    now: datetime | None = None,
) -> str:
    issued_at = now or datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return body + "." + _b64encode(signature)


def decode_token(token: str, secret: str, *, now: datetime) -> dict[str, Any]:
    body, separator, signature = token.partition(".")
    if not separator or not body or not signature:
        raise ApiError(401, "INVALID_TOKEN", "登录态无效")
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    try:
        provided = _b64decode(signature)
    except ValueError as exc:
        raise ApiError(401, "INVALID_TOKEN", "登录态无效") from exc
    if not hmac.compare_digest(expected, provided):
        raise ApiError(401, "INVALID_TOKEN", "登录态无效")
    try:
        payload = json.loads(_b64decode(body))
    except ValueError as exc:
        raise ApiError(401, "INVALID_TOKEN", "登录态无效") from exc
    if not isinstance(payload, dict):
        raise ApiError(401, "INVALID_TOKEN", "登录态无效")
    expires_at = payload.get("exp")
    if not isinstance(expires_at, int):
        raise ApiError(401, "INVALID_TOKEN", "登录态无效")
    if expires_at <= int(now.timestamp()):
        raise ApiError(401, "TOKEN_EXPIRED", "登录态已过期")
    return payload


def get_current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> AuthUser:
    header = request.headers.get("authorization", "")
    scheme, _, raw_token = header.partition(" ")
    if scheme.lower() != "bearer" or not raw_token.strip():
        raise ApiError(401, "MISSING_TOKEN", "缺少登录态")
    payload = decode_token(
        raw_token.strip(),
        request.app.state.settings.token_secret,
        now=request.app.state.clock(),
    )
    try:
        user_id = uuid.UUID(str(payload.get("sub")))
    except ValueError as exc:
        raise ApiError(401, "INVALID_TOKEN", "登录态无效") from exc
    user = session.get(MiniUser, user_id)
    if user is None or user.deleted_at is not None:
        raise ApiError(401, "USER_NOT_FOUND", "账号不存在")
    if not user.is_active:
        raise ApiError(401, "USER_DISABLED", "账号已停用")
    return AuthUser(id=user.id, org_id=user.org_id, display_name=user.display_name)

