"""联系方式识别/脱敏与内容安全单测。"""
from __future__ import annotations

import pytest

from app.services.text_guard import (
    REDACTION_MARK,
    KeywordContentSafety,
    SafetyVerdict,
    detect_contact,
    redact_contact,
)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("有事请拨 13812345678 联系", "cn_mobile"),
        ("手机 138-1234-5678 也可以", "cn_mobile"),
        ("座机 010-88886666 工作日接听", "cn_landline"),
        ("客服热线 400-123-4567", "service_hotline"),
        ("境外号码 +1 415 555 2671", "intl_phone"),
        ("邮箱 a.b+c@example.co 收资料", "email"),
        ("微信：buyer_2026 详聊", "wechat"),
        ("QQ 123456789 加一下", "qq"),
    ],
)
def test_detect_contact_kind(text, kind):
    assert kind in detect_contact(text)


def test_detect_contact_reports_each_kind_once():
    found = detect_contact("13812345678 或 13900001111，邮箱 a@b.com")
    assert found.count("cn_mobile") == 1
    assert "email" in found
    assert found.index("cn_mobile") < found.index("email")


def test_detect_contact_ignores_plain_numbers():
    assert detect_contact("2026 年 11 月 20 日，订单号 A1B2C3，金额 500 万元。") == []
    assert detect_contact("") == []
    assert detect_contact(None) == []


def test_redact_contact_masks_every_kind():
    text = "电话 13812345678，座机 010-88886666，邮箱 a@b.com，微信：buyer_2026"
    redacted = redact_contact(text)
    assert isinstance(redacted, str)
    for token in ("13812345678", "010-88886666", "a@b.com", "buyer_2026"):
        assert token not in redacted
    assert redacted.count(REDACTION_MARK) >= 4


def test_redact_contact_is_idempotent():
    once = redact_contact("电话 13812345678")
    assert redact_contact(once) == once
    assert redact_contact(None) is None


def test_keyword_safety_flags_blocked_terms():
    safety = KeywordContentSafety(("代开发票", "刷单返利"))
    verdict = safety.check("可以代开发票并做刷单返利")
    assert verdict == SafetyVerdict(safe=False, categories=("代开发票", "刷单返利"))
    assert safety.check("正常的技术合作洽谈").safe


def test_keyword_safety_is_case_insensitive():
    safety = KeywordContentSafety(("Spam",))
    assert safety.check("this is SPAM").safe is False


def test_keyword_safety_with_empty_blocklist_allows_all():
    safety = KeywordContentSafety(())
    assert safety.check("任意文本").safe is True
    assert safety.blocklist == ()

