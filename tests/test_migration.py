"""Alembic 迁移：建表、约束、索引与回滚。"""
from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parents[1]
BUSINESS_TABLES = {
    "organizations",
    "mini_users",
    "resources",
    "connect_requests",
    "outbox_events",
}


def make_config(db_path: Path) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", "sqlite+pysqlite:///" + db_path.as_posix())
    return config


def make_engine(db_path: Path):
    return create_engine("sqlite+pysqlite:///" + db_path.as_posix())


def test_upgrade_head_creates_schema(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db_path = tmp_path / "mig.db"
    command.upgrade(make_config(db_path), "head")
    engine = make_engine(db_path)
    inspector = inspect(engine)
    assert BUSINESS_TABLES <= set(inspector.get_table_names())
    indexes = {item["name"] for item in inspector.get_indexes("connect_requests")}
    assert "uq_connect_requests_active" in indexes
    with engine.connect() as connection:
        ddl = connection.execute(
            text("SELECT sql FROM sqlite_master WHERE name = 'connect_requests'")
        ).scalar_one()
    assert "ck_connect_requests_status" in ddl
    assert "ck_connect_requests_expected_way" in ddl
    engine.dispose()


def test_alembic_version_is_recorded(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db_path = tmp_path / "mig.db"
    command.upgrade(make_config(db_path), "head")
    engine = make_engine(db_path)
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == "0001"
    engine.dispose()


def test_upgrade_head_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db_path = tmp_path / "mig.db"
    config = make_config(db_path)
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    engine = make_engine(db_path)
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT version_num FROM alembic_version")).all()
    assert len(rows) == 1
    engine.dispose()


def test_downgrade_base_removes_business_tables(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db_path = tmp_path / "mig.db"
    config = make_config(db_path)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = make_engine(db_path)
    remaining = set(inspect(engine).get_table_names())
    assert BUSINESS_TABLES & remaining == set()
    engine.dispose()

