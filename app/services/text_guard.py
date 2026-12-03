"""联系方式识别、脱敏与内容安全检测。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

REDACTION_MARK = "[已隐藏]"

_PHONE_CN_MOBILE = re.compile(r"(?<!\d)1[3-9]\d(?:[\s\-]?\d{4}){2}(?!\d)")
_PHONE_CN_LANDLINE = re.compile(r"(?<!\d)0\d{2,3}[\s\-]?\d{7,8}(?!\d)")
_PHONE_HOTLINE = re.compile(r"(?<!\d)400[\s\-]?\d{3}[\s\-]?\d{4}(?!\d)")
_PHONE_INTL = re.compile(r"(?<!\d)\+\d{1,3}[\s\-]?(?:\d[\s\-]?){6,12}\d")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_WECHAT = re.compile(
    r"(?:微信|wechat|weixin|vx)\s*(?:号|id)?\s*[:：]?\s*[A-Za-z][A-Za-z0-9_\-]{4,19}",
    re.IGNORECASE,
)
_QQ = re.compile(r"(?:qq|扣扣)\s*(?:号)?\s*[:：]?\s*\d{5,11}", re.IGNORECASE)

CONTACT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("cn_mobile", _PHONE_CN_MOBILE),
    ("cn_landline", _PHONE_CN_LANDLINE),
    ("service_hotline", _PHONE_HOTLINE),
    ("intl_phone", _PHONE_INTL),
    ("email", _EMAIL),
    ("wechat", _WECHAT),
    ("qq", _QQ),
)


def detect_contact(text: str | None) -> list[str]:
    """返回命中的联系方式种类名；同一类只记一次。"""
    if not text:
        return []
    found: list[str] = []
    for name, pattern in CONTACT_PATTERNS:
        if name not in found and pattern.search(text):
            found.append(name)
    return found


def redact_contact(text: str | None) -> str | None:
    """把联系方式替换为占位标记，用于对外响应脱敏。"""
    if not text:
        return text
    redacted = text
    for _name, pattern in CONTACT_PATTERNS:
        redacted = pattern.sub(REDACTION_MARK, redacted)
    return redacted


@dataclass(frozen=True)
class SafetyVerdict:
    safe: bool
    categories: tuple[str, ...] = ()


class ContentSafety(Protocol):
    def check(self, text: str) -> SafetyVerdict:
        ...


class KeywordContentSafety:
    """可替换为内容安全服务的本地实现：命中词库即判不安全。"""

    def __init__(self, blocklist: tuple[str, ...]) -> None:
        self._blocklist = tuple(term.strip().lower() for term in blocklist if term.strip())

    @property
    def blocklist(self) -> tuple[str, ...]:
        return self._blocklist

    def check(self, text: str) -> SafetyVerdict:
        lowered = text.lower()
        hits = tuple(term for term in self._blocklist if term in lowered)
        return SafetyVerdict(safe=not hits, categories=hits)

