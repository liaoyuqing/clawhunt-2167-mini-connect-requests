"""Pydantic 模型：入参与出参。出参不含任何联系方式字段。"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import ConnectRequestStatus, ExpectedWay

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class ConnectRequestCreate(BaseModel):
    """提交对接意向的请求体。"""

    model_config = ConfigDict(extra="forbid")

    intent: str = Field(
        min_length=10,
        max_length=300,
        description="对接诉求，10-300 字，不得包含联系方式",
    )
    expected_way: ExpectedWay = Field(description="期望对接方式：线上/线下/活动")

    @field_validator("intent", mode="before")
    @classmethod
    def _normalize_intent(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if _CONTROL_CHARS.search(stripped):
            raise ValueError("intent contains control characters")
        return stripped


class ResourceBrief(BaseModel):
    id: uuid.UUID
    title: str


class CounterpartOrgBrief(BaseModel):
    id: uuid.UUID
    short_name: str


class ConnectRequestOut(BaseModel):
    """我的对接列表项：只含业务展示字段，无双方联系方式。"""

    id: uuid.UUID
    status: ConnectRequestStatus
    expected_way: ExpectedWay
    intent: str
    resource: ResourceBrief
    counterpart_org: CounterpartOrgBrief
    submitted_at: datetime
    status_changed_at: datetime
    staff_note_public: str | None = None


class ConnectRequestCreated(ConnectRequestOut):
    lead_sync: Literal["synced", "queued"]


class ConnectRequestPage(BaseModel):
    items: list[ConnectRequestOut]
    page: int
    page_size: int
    total: int
    has_more: bool


class HealthOut(BaseModel):
    status: str

