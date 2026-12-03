"""pytest 夹具：独立 SQLite 库、固定时钟、记录型线索桩。"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base, build_engine, build_session_factory
from app.main import create_app
from app.services.leads import RecordingStubLeadClient

from tests.support import SECRET, FakeClock, World, seed_world


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    database_url = "sqlite+pysqlite:///" + (tmp_path / "test.db").as_posix()
    return Settings(
        database_url=database_url,
        token_secret=SECRET,
        daily_submit_limit=10,
        quota_utc_offset_minutes=480,
        page_size_default=20,
        page_size_max=50,
    )


@pytest.fixture
def engine(settings: Settings):
    ready = build_engine(settings.database_url)
    Base.metadata.create_all(ready)
    yield ready
    ready.dispose()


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

