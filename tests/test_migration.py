"""迁移链在真实 PostgreSQL 16 上的验收：每个用例独立 scratch 库，upgrade/downgrade 均实跑。"""
from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
BUSINESS_TABLES = (
    "outbox_events",
    "connect_requests",
    "resources",
    "mini_users",
    "organizations",
)


def _base_url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.exit("DATABASE_URL 必须指向 PostgreSQL", returncode=2)
    return url


def _alembic_config(url: str, monkeypatch: pytest.MonkeyPatch) -> Config:
    """env.py 优先读取 DATABASE_URL，因此这里必须同步设置环境变量。"""
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture
def scratch_url() -> Iterator[str]:
    """在同一个 PostgreSQL 实例里建一个随机库，跑完删除，不污染验收库。"""
    base = _base_url()
    name = "clawhunt2167_mig_" + uuid.uuid4().hex[:10]
    admin = create_engine(make_url(base).set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = str(make_url(base).set(database=name))
    try:
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def _scalar(url: str, sql: str) -> object:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return connection.execute(text(sql)).scalar_one()
    finally:
        engine.dispose()


def test_upgrade_head_creates_schema(scratch_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    command.upgrade(_alembic_config(scratch_url, monkeypatch), "head")
    engine = create_engine(scratch_url)
    try:
        with engine.connect() as connection:
            tables = set(
                connection.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).scalars()
            )
            assert set(BUSINESS_TABLES) <= tables
            ddl = connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = 'uq_connect_requests_active'"
                )
            ).scalar_one()
            assert ddl.startswith("CREATE UNIQUE INDEX")
            assert "WHERE" in ddl
            assert "'submitted'" in ddl and "'following'" in ddl
            assert "deleted_at IS NULL" in ddl
            checks = set(
                connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'connect_requests'::regclass AND contype = 'c'"
                    )
                ).scalars()
            )
            assert {"ck_connect_requests_status", "ck_connect_requests_expected_way"} <= checks
    finally:
        engine.dispose()


def test_alembic_version_is_recorded(scratch_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    command.upgrade(_alembic_config(scratch_url, monkeypatch), "head")
    assert _scalar(scratch_url, "SELECT version_num FROM alembic_version") == "0001"


def test_upgrade_head_is_idempotent(scratch_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _alembic_config(scratch_url, monkeypatch)
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    count = _scalar(scratch_url, "SELECT count(*) FROM alembic_version")
    assert count == 1


def test_downgrade_base_removes_business_tables(
    scratch_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _alembic_config(scratch_url, monkeypatch)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = create_engine(scratch_url)
    try:
        with engine.connect() as connection:
            for table in BUSINESS_TABLES:
                remaining = connection.execute(
                    text(f"SELECT to_regclass('public.{table}')")
                ).scalar_one()
                assert remaining is None
    finally:
        engine.dispose()
