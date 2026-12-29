"""Tokens each person used per UTC day, for Nova Code's daily budget.

Shared through Redis when REDIS_URL is set (so every copy sees the same total), else kept in this process.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone


from nova.storage.redis import get_redis, make_client, redis_enabled

DAY_KEY_TTL_SECONDS = 48 * 3600


def _day(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%d")


class DailyUsage:
    def __init__(self, *, url: str | None = None, prefix: str = "novacode:", shared: bool | None = None) -> None:
        self.prefix = prefix
        use_redis = bool(url) or (redis_enabled() if shared is None else shared)
        self.redis = (make_client(url) if url else get_redis()) if use_redis else None
        self._lock = threading.Lock()
        self._counts: dict[tuple[str, str], int] = {}

    def _key(self, owner_id: str, now: datetime | None) -> str:
        return f"{self.prefix}usage:{owner_id}:{_day(now)}"

    def add(self, owner_id: str, tokens: int, *, now: datetime | None = None) -> int:
        """Add tokens to today's total (UTC). Returns the new total."""
        tokens = max(0, int(tokens))
        if self.redis is not None:
            pipe = self.redis.pipeline()
            pipe.incrby(self._key(owner_id, now), tokens)
            pipe.expire(self._key(owner_id, now), DAY_KEY_TTL_SECONDS)
            return int(pipe.execute()[0])
        with self._lock:
            key = (str(owner_id), _day(now))
            self._counts[key] = self._counts.get(key, 0) + tokens
            return self._counts[key]

    def today(self, owner_id: str, *, now: datetime | None = None) -> int:
        if self.redis is not None:
            return int(self.redis.get(self._key(owner_id, now)) or 0)
        with self._lock:
            return self._counts.get((str(owner_id), _day(now)), 0)


_usage: DailyUsage | None = None


def get_usage() -> DailyUsage:
    global _usage
    if _usage is None:
        _usage = DailyUsage()
    return _usage
