"""应用配置：只从环境变量读取，密钥不落盘。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


DEFAULT_BLOCKLIST: tuple[str, ...] = (
    "代开发票",
    "刷单返利",
    "网络赌博",
    "色情服务",
    "办假证",
    "高利贷",
    "洗钱",
    "枪支买卖",
)


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    token_secret: str = "insecure-local-dev-secret"
    token_ttl_seconds: int = 12 * 3600
    daily_submit_limit: int = 10
    quota_utc_offset_minutes: int = 480
    page_size_default: int = 20
    page_size_max: int = 50
    lead_service_url: str | None = None
    lead_timeout_seconds: float = 3.0
    content_blocklist: tuple[str, ...] = DEFAULT_BLOCKLIST
    outbox_max_attempts: int = 10


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """从环境变量装载配置；缺省值仅用于本地自测。"""
    env = os.environ if env is None else env
    raw_blocklist = env.get("CONTENT_SAFETY_BLOCKLIST", "")
    blocklist = tuple(item.strip() for item in raw_blocklist.split(",") if item.strip())
    settings = Settings(
        database_url=env.get("DATABASE_URL", ""),
        token_secret=env.get("MINI_TOKEN_SECRET", Settings.token_secret),
        token_ttl_seconds=_int(env, "MINI_TOKEN_TTL_SECONDS", Settings.token_ttl_seconds),
        daily_submit_limit=_int(env, "CONNECT_DAILY_LIMIT", Settings.daily_submit_limit),
        quota_utc_offset_minutes=_int(env, "QUOTA_UTC_OFFSET_MINUTES", Settings.quota_utc_offset_minutes),
        page_size_default=_int(env, "PAGE_SIZE_DEFAULT", Settings.page_size_default),
        page_size_max=_int(env, "PAGE_SIZE_MAX", Settings.page_size_max),
        lead_service_url=env.get("LEAD_SERVICE_URL") or None,
        lead_timeout_seconds=float(env.get("LEAD_TIMEOUT_SECONDS", "3.0")),
        content_blocklist=blocklist or DEFAULT_BLOCKLIST,
        outbox_max_attempts=_int(env, "OUTBOX_MAX_ATTEMPTS", Settings.outbox_max_attempts),
    )
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL 未配置：请提供 PostgreSQL 连接串（postgresql+psycopg://...）")
    return settings

