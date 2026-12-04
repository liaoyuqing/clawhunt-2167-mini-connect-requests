"""数据库层约束：枚举 CHECK、活跃唯一索引、时间戳时区。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models import ConnectRequest, UtcDateTime
from tests.support import FIXED_NOW, SITE_ID


def build_row(world, status: str = "submitted", way: str = "online", resource_id=None):
    return ConnectRequest(
        org_id=world.requester_org_id,
        site_id=SITE_ID,
        resource_id=resource_id or world.published_resource_id,
        resource_org_id=world.owner_org_id,
        requester_user_id=world.user_id,
        intent="测试用对接诉求描述",
        expected_way=way,
        status=status,
        submitted_at=FIXED_NOW,
        status_changed_at=FIXED_NOW,
        created_at=FIXED_NOW,
        updated_at=FIXED_NOW,
    )


def test_unknown_status_is_rejected_by_check_constraint(session_factory, world):
    with session_factory() as session:
        session.add(build_row(world, status="bogus"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_unknown_expected_way_is_rejected_by_check_constraint(session_factory, world):
    with session_factory() as session:
        session.add(build_row(world, way="fax"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_partial_unique_index_blocks_second_active_row(session_factory, world):
    with session_factory() as session:
        session.add(build_row(world))
        session.commit()
    with session_factory() as session:
        session.add(build_row(world))
        with pytest.raises(IntegrityError):
            session.commit()


def test_partial_unique_index_allows_new_row_after_withdraw(session_factory, world):
    with session_factory() as session:
        session.add(build_row(world, status="withdrawn"))
        session.commit()
    with session_factory() as session:
        session.add(build_row(world))
        session.commit()
    with session_factory() as session:
        rows = list(session.scalars(select(ConnectRequest)))
    assert sorted(row.status for row in rows) == ["submitted", "withdrawn"]


def test_timestamps_round_trip_as_utc(session_factory, world):
    with session_factory() as session:
        session.add(build_row(world))
        session.commit()
    with session_factory() as session:
        row = session.scalars(select(ConnectRequest)).one()
        assert row.submitted_at.tzinfo is not None
        assert row.submitted_at.utcoffset() == timedelta(0)
        assert row.submitted_at == FIXED_NOW
        assert row.created_at == FIXED_NOW


def test_naive_datetime_is_rejected_by_type():
    column_type = UtcDateTime()
    with pytest.raises(ValueError):
        column_type.process_bind_param(datetime(2026, 11, 20, 2, 0), None)


def test_naive_value_read_back_gets_utc_tzinfo():
    column_type = UtcDateTime()
    value = column_type.process_result_value(datetime(2026, 11, 20, 2, 0), None)
    assert value is not None
    assert value.tzinfo == timezone.utc


def test_active_unique_index_is_partial_in_postgres_catalog(engine):
    """PG 目录里必须能看到带谓词的部分唯一索引，而不是整列唯一。"""
    with engine.connect() as connection:
        ddl = connection.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE schemaname = current_schema() AND indexname = 'uq_connect_requests_active'"
            )
        ).scalar_one()
    assert ddl.startswith("CREATE UNIQUE INDEX")
    assert "WHERE" in ddl
    assert "'submitted'" in ddl and "'following'" in ddl
    assert "deleted_at IS NULL" in ddl


def test_partial_unique_index_allows_non_active_status_on_postgres(session_factory, world):
    """活跃行存在时，同键的 closed / withdrawn 行必须能插入，证明索引是部分索引。"""
    with session_factory() as session:
        session.add(build_row(world))
        session.commit()
    for status in ("closed", "withdrawn"):
        with session_factory() as session:
            session.add(build_row(world, status=status))
            session.commit()
    with session_factory() as session:
        assert len(list(session.scalars(select(ConnectRequest)))) == 3


def test_check_constraints_exist_in_postgres_catalog(engine):
    with engine.connect() as connection:
        names = set(
            connection.execute(
                text(
                    "SELECT conname FROM pg_constraint "
                    "WHERE conrelid = 'connect_requests'::regclass AND contype = 'c'"
                )
            ).scalars()
        )
    assert {"ck_connect_requests_status", "ck_connect_requests_expected_way"} <= names
