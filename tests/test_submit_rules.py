"""提交业务规则：本企业资源 422、重复 409、联系方式与内容安全 422。"""
from __future__ import annotations

import uuid

import pytest

from app.services.text_guard import SafetyVerdict
from tests.support import (
    auth_header,
    load_events,
    load_requests,
    set_request_status,
    submit,
    submit_payload,
)


def test_submit_own_resource_returns_422(client, world, lead_client, session_factory):
    response = submit(client, world, world.own_resource_id)
    assert response.status_code == 422
    assert response.json()["code"] == "OWN_RESOURCE"
    assert load_requests(session_factory) == []
    assert lead_client.calls == []
    assert load_events(session_factory) == []


def test_own_org_is_read_from_database_not_token(client, world):
    # 令牌只带用户 id；本企业判定必须来自数据库中的 org_id
    response = submit(client, world, world.third_resource_id, token=world.other_token)
    assert response.status_code == 422
    assert response.json()["code"] == "OWN_RESOURCE"


def test_duplicate_active_request_returns_409(client, world, lead_client):
    assert submit(client, world).status_code == 201
    response = submit(client, world)
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "DUPLICATE_ACTIVE_REQUEST"
    assert body["details"]["resource_id"] == str(world.published_resource_id)
    assert len(lead_client.calls) == 1


def test_following_status_still_blocks_duplicate(client, world, session_factory):
    request_id = submit(client, world).json()["id"]
    set_request_status(session_factory, uuid.UUID(request_id), "following")
    response = submit(client, world)
    assert response.status_code == 409
    assert response.json()["code"] == "DUPLICATE_ACTIVE_REQUEST"


def test_duplicate_rule_is_per_user_and_resource(client, world):
    assert submit(client, world).status_code == 201
    assert submit(client, world, world.extra_resource_ids[0]).status_code == 201
    other = submit(client, world, world.published_resource_id, token=world.other_token)
    assert other.status_code == 201
    assert other.json()["counterpart_org"]["short_name"] == "远山智造"


CONTACT_CASES = [
    "希望与贵司对接，请拨打 13812345678 联系我，谢谢配合。",
    "我的邮箱是 buyer@example.com，方便的话把资料发过来。",
    "可以加微信：buyer_2026 详聊合作细节。",
    "QQ 号 12345678，方便的话加一下细聊。",
    "Please call +86 138 1234 5678 to discuss the plan.",
    "座机 010-88886666 工作日都有人接听。",
]


@pytest.mark.parametrize("intent", CONTACT_CASES)
def test_intent_with_contact_info_returns_422(client, world, intent, session_factory):
    response = submit(client, world, intent=intent)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "INTENT_CONTACT_INFO"
    patterns = body["details"]["patterns"]
    assert patterns
    assert set(patterns) <= {
        "cn_mobile",
        "cn_landline",
        "service_hotline",
        "intl_phone",
        "email",
        "wechat",
        "qq",
    }
    assert "13812345678" not in response.text
    assert "buyer@example.com" not in response.text
    assert "buyer_2026" not in response.text
    assert load_requests(session_factory) == []


def test_plain_numbers_are_not_treated_as_contact(client, world):
    intent = "2026 年预计采购 500 万元，希望 3 月前完成对接与排期。"
    response = submit(client, world, intent=intent)
    assert response.status_code == 201


def test_unsafe_content_returns_422(client, world, session_factory, lead_client):
    intent = "可以帮忙代开发票并做成刷单返利，细节私下沟通即可。"
    response = submit(client, world, intent=intent)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "INTENT_CONTENT_UNSAFE"
    assert body["details"] == {"policy": "content_safety"}
    assert "代开发票" not in response.text
    assert load_requests(session_factory) == []
    assert lead_client.calls == []


class RejectAllSafety:
    def check(self, text: str) -> SafetyVerdict:
        return SafetyVerdict(safe=False, categories=("custom",))


def test_content_safety_is_replaceable(client, app, world):
    app.state.safety = RejectAllSafety()
    response = submit(client, world, intent="这是一段完全正常且长度足够的对接诉求描述。")
    assert response.status_code == 422
    assert response.json()["code"] == "INTENT_CONTENT_UNSAFE"


def test_contact_check_runs_before_content_safety(client, world):
    # 同时含联系方式与违规词时，先按联系方式拦截，避免把违规文本送进检测服务
    intent = "代开发票请联系 13812345678 详聊。"
    response = submit(client, world, intent=intent)
    assert response.status_code == 422
    assert response.json()["code"] == "INTENT_CONTACT_INFO"


def test_duplicate_checked_before_daily_limit(client, world, clock):
    for index in range(10):
        assert submit(client, world, world.extra_resource_ids[index]).status_code == 201
    duplicate = submit(client, world, world.extra_resource_ids[0])
    assert duplicate.status_code == 409


