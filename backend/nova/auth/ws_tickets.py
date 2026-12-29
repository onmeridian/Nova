"""Short, one-use tickets that open a WebSocket.

A browser cannot send an Authorization header with a WebSocket, so whatever it uses to sign in
ends up in the address, and addresses end up in logs. A ticket is worthless once it has been used.
"""

from __future__ import annotations

import secrets
import time

import redis

from nova.storage.redis import get_async_redis, redis_enabled

TICKET_TTL_SECONDS = 30
_PREFIX = "nova:ws-ticket:"
_local: dict[str, tuple[float, str]] = {}  # without Redis there is one backend copy
_now = time.monotonic


async def create_ticket(access_token: str) -> str:
    """A ticket standing in for this access token; the usual sign-in checks run when it is used."""
    ticket = secrets.token_urlsafe(32)
    if redis_enabled():
        try:
            await get_async_redis().set(_PREFIX + ticket, access_token, ex=TICKET_TTL_SECONDS)
            return ticket
        except redis.RedisError:
            pass  # keep it here: live pages still work on this copy while Redis is down
    for old in [key for key, (expires, _) in _local.items() if expires <= _now()]:
        del _local[old]
    _local[ticket] = (_now() + TICKET_TTL_SECONDS, access_token)
    return ticket


async def redeem_ticket(ticket: str) -> str | None:
    """The access token behind the ticket, once."""
    expires, access_token = _local.pop(ticket, (0.0, None))
    if access_token is not None:
        return access_token if expires > _now() else None
    if not redis_enabled():
        return None
    try:
        return await get_async_redis().getdel(_PREFIX + ticket)
    except redis.RedisError:
        return None
