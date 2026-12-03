"""商机线索服务对接：接口协议 + 默认桩 + HTTP 客户端。"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import httpx


class LeadSyncError(RuntimeError):
    """线索服务不可用或返回异常。"""


@dataclass(frozen=True)
class LeadDraft:
    connect_request_id: str
    resource_id: str
    resource_title: str
    requester_user_id: str
    requester_org_id: str
    resource_org_id: str
    expected_way: str
    intent: str
    submitted_at: datetime

    def to_payload(self) -> dict[str, Any]:
        return {
            "connect_request_id": self.connect_request_id,
            "resource_id": self.resource_id,
            "resource_title": self.resource_title,
            "requester_user_id": self.requester_user_id,
            "requester_org_id": self.requester_org_id,
            "resource_org_id": self.resource_org_id,
            "expected_way": self.expected_way,
            "intent": self.intent,
            "submitted_at": self.submitted_at.isoformat(),
        }


class LeadClient(Protocol):
    def create_lead(self, draft: LeadDraft) -> str:
        ...


class RecordingStubLeadClient:
    """资源对接模块的默认桩：记录每次调用并返回可预测的线索号。"""

    def __init__(self) -> None:
        self.calls: list[LeadDraft] = []
        self._lock = threading.Lock()
        self._sequence = 0

    def create_lead(self, draft: LeadDraft) -> str:
        with self._lock:
            self.calls.append(draft)
            self._sequence += 1
            return "LEAD-STUB-" + str(self._sequence).zfill(6)


class HttpLeadClient:
    """真实线索服务客户端。

    契约：POST {base_url}/internal/v1/leads，请求头 Idempotency-Key 为对接意向 id，
    响应体至少包含 lead_id。
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 3.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client

    def create_lead(self, draft: LeadDraft) -> str:
        url = self._base_url + "/internal/v1/leads"
        headers = {"Idempotency-Key": draft.connect_request_id}
        try:
            if self._client is not None:
                response = self._client.post(
                    url, json=draft.to_payload(), headers=headers, timeout=self._timeout
                )
            else:
                response = httpx.post(
                    url, json=draft.to_payload(), headers=headers, timeout=self._timeout
                )
        except httpx.HTTPError as exc:
            raise LeadSyncError("lead service request failed") from exc
        if response.status_code >= 300:
            raise LeadSyncError("lead service returned status " + str(response.status_code))
        try:
            body = response.json()
        except ValueError as exc:
            raise LeadSyncError("lead service returned non-json body") from exc
        lead_id = body.get("lead_id") if isinstance(body, dict) else None
        if not lead_id:
            raise LeadSyncError("lead service response misses lead_id")
        return str(lead_id)

