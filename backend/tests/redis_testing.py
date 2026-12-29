"""Helpers for tests that need a real Redis: they skip unless NOVA_CODE_TEST_REDIS_URL reaches one."""

from __future__ import annotations

import os
import unittest
import uuid

_checked: dict[str, bool] = {}


def test_redis_url() -> str | None:
    url = os.getenv("NOVA_CODE_TEST_REDIS_URL", "").strip()
    if not url:
        return None
    if url not in _checked:
        try:
            import redis

            redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1).ping()
            _checked[url] = True
        except Exception:  # noqa: BLE001 - any failure means "no test Redis"
            _checked[url] = False
    return url if _checked[url] else None


test_redis_url.__test__ = False  # not a pytest test


class RedisTestCase(unittest.IsolatedAsyncioTestCase):
    """A test with its own key prefix on the test Redis; skipped when none is reachable."""

    def setUp(self) -> None:
        url = test_redis_url()
        if url is None:
            self.skipTest("no test Redis (set NOVA_CODE_TEST_REDIS_URL)")
        import redis

        self.url = url
        self.prefix = f"t{uuid.uuid4().hex[:10]}:"
        self.raw = redis.Redis.from_url(url, decode_responses=True)
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        keys = list(self.raw.scan_iter(f"{self.prefix}*"))
        if keys:
            self.raw.delete(*keys)
        self.raw.close()
