"""Mask secrets before document text reaches the model or is written under .nova/."""

from __future__ import annotations

import re

REDACTED = "[redacted]"

_WHOLE = [
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
]
# A key whose BEGIN or END line is in another page or chunk: mask from BEGIN to the end, or from the start to END.
_KEY_TAIL = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*\Z", re.S)
_KEY_HEAD = re.compile(r"\A.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S)
# Lines of key material without either marker (the middle of a split key): 3+ lines of 60+ base64 characters.
_KEY_BODY = re.compile(r"(?:^[A-Za-z0-9+/=]{60,}[ \t]*(?:\n|\Z)){3,}", re.M)
_CONNECTION = re.compile(r"(?i)\b(AccountKey|SharedAccessKey|Password|Pwd)=([^;\s]+)")
_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Za-z_-]*(?:password|passwd|secret|token|api[_-]?key)[A-Za-z_-]*)(\s*[:=]\s*)([\"']?)([^\s\"']{8,})\3")


def redact(text: str) -> str:
    if not text:
        return text
    for pattern in _WHOLE:
        text = pattern.sub(REDACTED, text)
    text = _KEY_TAIL.sub(REDACTED, text)
    text = _KEY_HEAD.sub(REDACTED, text)
    text = _KEY_BODY.sub(REDACTED + "\n", text)
    text = _CONNECTION.sub(lambda m: f"{m.group(1)}={REDACTED}", text)
    return _ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}{m.group(3)}", text)
