"""pytest 夹具：真实 PostgreSQL 16（alembic 迁移建表）、固定时钟、记录型线索桩。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings
from app.db import build_engine, build_session_factory
from app.main import create_app
from app.services.leads import RecordingStubLeadClient

from tests.support import SECRET, FakeClock, World, seed_world

ROOT = Path(__file__).resolve().parents[1]
BUSINESS_TABLES = (
    "outbox_events",
    "connect_requests",
    "resources",
    "mini_users",
    "organizations",
)


def _require_postgres_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        pytest.exit("DATABASE_URL 未设置：本套测试要求 PostgreSQL 16 连接串。", returncode=2)
    if not url.startswith("postgresql"):
        pytest.exit("DATABASE_URL 必须为 postgresql+psycopg://... 形式。", returncode=2)
    return url


@pytest.fixture(scope="session")
def database_url() -> str:
    """连接串只从环境变量读取；建表由 alembic 迁移链完成，不用 create_all。"""
    url = _require_postgres_url()
    env = dict(os.environ, DATABASE_URL=url)
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        pytest.exit(f"alembic upgrade head 失败：\n{completed.stdout}\n{completed.stderr}", returncode=2)
    return url


@pytest.fixture
def settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        token_secret=SECRET,
        daily_submit_limit=10,
        quota_utc_offset_minutes=480,
        page_size_default=20,
        page_size_max=50,
    )


@pytest.fixture
def engine(database_url: str):
    ready = build_engine(database_url)
    yield ready
    ready.dispose()


@pytest.fixture(autouse=True)
def clean_database(engine) -> Iterator[None]:
    """每个用例前清空业务表，保证用例之间互不依赖且可重复执行。"""
    statement = "TRUNCATE TABLE " + ", ".join(BUSINESS_TABLES) + " RESTART IDENTITY CASCADE"
    with engine.begin() as connection:
        connection.execute(text(statement))
    yield


@pytest.fixture
def session_factory(engine):
    return build_session_factory(engine)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def lead_client() -> RecordingStubLeadClient:
    return RecordingStubLeadClient()


@pytest.fixture
def app(settings: Settings, engine, clock: FakeClock, lead_client: RecordingStubLeadClient):
    return create_app(settings, engine=engine, lead_client=lead_client, clock=clock)


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def world(session_factory, settings: Settings) -> World:
    return seed_world(session_factory, settings)
