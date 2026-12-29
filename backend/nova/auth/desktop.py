"""One-time codes that let the desktop app sign in without a password (RFC 7636, S256)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from nova.storage.redis import get_async_redis, redis_enabled

CODE_TTL_SECONDS = 120
_PREFIX = "nova:desktop-code:"
_local: dict[str, tuple[float, str]] = {}  # without Redis there is one backend copy
_now = time.monotonic


def _challenge_of(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


async def create_code(user_id: str, challenge: str) -> str:
    code = secrets.token_urlsafe(32)
    value = json.dumps({"user": user_id, "challenge": challenge})
    if redis_enabled():
        await get_async_redis().set(_PREFIX + code, value, ex=CODE_TTL_SECONDS)
    else:
        for old in [k for k, (expires, _) in _local.items() if expires <= _now()]:
            del _local[old]
        _local[code] = (_now() + CODE_TTL_SECONDS, value)
    return code


async def redeem(code: str, verifier: str) -> str | None:
    """The user id, once. Any attempt uses the code up."""
    if redis_enabled():
        value = await get_async_redis().getdel(_PREFIX + code)
    else:
        expires, value = _local.pop(code, (0.0, None))
        value = value if expires > _now() else None
    if value is None:
        return None
    stored = json.loads(value)
    return stored["user"] if hmac.compare_digest(stored["challenge"], _challenge_of(verifier)) else None
