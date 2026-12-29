"""Nova state shared by several backend copies: Microsoft consent flows, rate limits, the start-up lock."""

import asyncio
import time
import unittest
from unittest import mock

import httpx
from pymongo.errors import DuplicateKeyError

from nova.auth.rate_limiter import InMemoryRateLimiter, RedisRateLimiter
from nova.settings import settings
from nova.storage import redis as nova_redis
from nova.tools.mcp.microsoft_setup import MemoryFlowStore, MicrosoftSetupError, MicrosoftSetupService, \
    RedisFlowStore, SetupConfig
from tests.redis_testing import RedisTestCase
from tests.test_microsoft_setup import ADMIN, MCP, TOKEN, FakeMcp

KWARGS = dict(user=ADMIN, connection_id="conn1", version="1.0.0", connection_endpoint=MCP + "/mcp")


def shape(result):
    return (result.allowed, result.limit, result.remaining, result.retry_after, result.reset_seconds)


class FlowTests(RedisTestCase):
    def service(self, fake, now):
        return MicrosoftSetupService(config_factory=lambda: SetupConfig(url=MCP + "/mcp", token=TOKEN),
                                     transport=httpx.MockTransport(fake.handler), clock=lambda: now[0],
                                     flow_store=RedisFlowStore(url=self.url, prefix=self.prefix))

    async def test_flow_started_on_a_polled_on_b(self):
        fake, now = FakeMcp(), [1000.0]
        a, b = self.service(fake, now), self.service(fake, now)
        started = await a.start(**KWARGS, resource="graph")
        self.assertEqual((await b.status(**KWARGS, flow_id=started["flow_id"]))["flow_status"], "pending")
        fake.consent["graph"] = True
        self.assertEqual((await b.status(**KWARGS, flow_id=started["flow_id"]))["flow_status"], "connected")
        with self.assertRaises(MicrosoftSetupError):  # finished flows are gone for every copy
            await a.status(**KWARGS, flow_id=started["flow_id"])

    async def test_flow_cap_counts_all_copies(self):
        fake, now = FakeMcp(), [1000.0]
        a, b = self.service(fake, now), self.service(fake, now)
        with mock.patch("nova.tools.mcp.microsoft_setup.MAX_FLOWS", 3):
            await a.start(**KWARGS, resource="graph")
            await b.start(**KWARGS, resource="graph")
            await a.start(**KWARGS, resource="partner")
            with self.assertRaises(MicrosoftSetupError) as caught:
                await b.start(**KWARGS, resource="partner")
        self.assertEqual(caught.exception.code, "too_many_flows")

    async def test_flow_expires(self):
        fake, now = FakeMcp(), [1000.0]
        a, b = self.service(fake, now), self.service(fake, now)
        started = await a.start(**KWARGS, resource="partner")
        key = f"{self.prefix}msflow:{started['flow_id']}"
        self.assertTrue(0 < self.raw.ttl(key) <= 600 + 120)
        now[0] += 601
        self.assertEqual((await b.status(**KWARGS, flow_id=started["flow_id"]))["flow_status"], "expired")
        self.assertIsNone(self.raw.get(key))

    def test_memory_store_is_default_without_redis(self):
        with mock.patch.object(settings, "REDIS_URL", ""):
            self.assertIsInstance(MicrosoftSetupService()._store(), MemoryFlowStore)


class MemoryLimiterTests(unittest.TestCase):
    def test_the_wait_is_never_longer_than_the_window(self):
        started = next(t / 1000 for t in range(1, 1_000_000) if (t / 1000 + 60) - t / 1000 > 60)  # rounds up
        limiter = InMemoryRateLimiter()
        with mock.patch("time.monotonic", return_value=started):
            allowed, refused = (limiter.check_and_consume_detailed("k", 1, 60) for _ in range(2))
        self.assertEqual((allowed.allowed, allowed.reset_seconds), (True, 60))
        self.assertEqual((refused.allowed, refused.retry_after), (False, 60))


class LimiterTests(RedisTestCase):
    def limiter(self):
        return RedisRateLimiter(url=self.url, prefix=self.prefix)

    async def test_redis_limiter_matches_memory_limiter(self):
        memory, shared = InMemoryRateLimiter(), self.limiter()
        mine = [shape(memory.check_and_consume_detailed("k", 5, 60)) for _ in range(7)]
        theirs = [shape(shared.check_and_consume_detailed("k", 5, 60)) for _ in range(7)]
        self.assertEqual(theirs, mine)
        self.assertEqual([r[0] for r in theirs], [True] * 5 + [False] * 2)
        self.assertEqual(shared.check_and_consume("k", 5, 60), (False, 60))
        self.assertGreater(self.raw.pttl(f"{self.prefix}rl:k"), 0)

    async def test_rate_limit_shared_by_two_copies(self):
        a, b = self.limiter(), self.limiter()
        allowed = [lim.check_and_consume_detailed("user:1", 4, 60).allowed for lim in (a, b, a, b, a, b)]
        self.assertEqual(allowed, [True, True, True, True, False, False])
        a.reset("user:1")
        self.assertTrue(b.check_and_consume_detailed("user:1", 4, 60).allowed)

    async def test_rate_limit_uses_redis_time_not_local_clock(self):
        a, b = self.limiter(), self.limiter()
        for _ in range(3):
            a.check_and_consume_detailed("clock", 3, 60)
        future = time.time() + 3600
        with mock.patch("time.time", return_value=future), mock.patch("time.monotonic", return_value=future):
            result = b.check_and_consume_detailed("clock", 3, 60)  # a copy whose clock is an hour ahead
        self.assertFalse(result.allowed)
        self.assertGreater(result.retry_after, 50)

    async def test_limiter_falls_back_when_redis_down(self):
        down = RedisRateLimiter(url="redis://127.0.0.1:1/0", prefix=self.prefix)
        began = time.monotonic()
        with self.assertLogs("nova.auth.rate_limiter", level="WARNING") as logs:
            results = [down.check_and_consume_detailed("k", 2, 60).allowed for _ in range(3)]
        self.assertEqual(results, [True, True, False])
        self.assertLess(time.monotonic() - began, 1.5)  # only the first request waits for Redis
        self.assertEqual(len(logs.records), 1)  # warned once, not once per request


class StartupLockTests(RedisTestCase):
    async def test_startup_passes_never_overlap(self):
        spans = []

        async def copy(name):
            async with nova_redis.startup_lock(name=f"{self.prefix}startup", url=self.url, poll_seconds=0.05):
                start = time.monotonic()
                await asyncio.sleep(0.3)
                spans.append((start, time.monotonic(), name))

        await asyncio.gather(copy("a"), copy("b"), copy("c"))
        spans.sort()
        self.assertEqual(len(spans), 3)
        for (_, end, _), (start, _, _) in zip(spans, spans[1:], strict=False):
            self.assertLessEqual(end, start)
        self.assertIsNone(self.raw.get(f"{self.prefix}startup"))

    async def test_waiting_copy_proceeds_after_the_wait_limit(self):
        self.raw.set(f"{self.prefix}startup", "someone-else", px=60_000)
        began = time.monotonic()
        async with nova_redis.startup_lock(name=f"{self.prefix}startup", url=self.url, poll_seconds=0.05,
                                           wait_seconds=0.3):
            waited = time.monotonic() - began
        self.assertGreaterEqual(waited, 0.3)
        self.assertEqual(self.raw.get(f"{self.prefix}startup"), "someone-else")  # not ours to delete


class NoRedisTests(unittest.IsolatedAsyncioTestCase):
    async def test_startup_lock_is_a_no_op_without_redis(self):
        with mock.patch.object(settings, "REDIS_URL", ""), \
                mock.patch.object(nova_redis, "get_async_redis", side_effect=AssertionError("no Redis")):
            async with nova_redis.startup_lock():
                pass

    async def test_seed_default_user_tolerates_duplicate(self):
        import main

        class Users:
            async def find_one(self, query):
                return None  # another copy is inserting at the same moment

            async def insert_one(self, doc):
                raise DuplicateKeyError("E11000 duplicate key")

        db = mock.Mock(users=Users())
        with mock.patch.object(settings, "SEED_DEFAULT_USER", True), mock.patch.object(main, "get_db", return_value=db):
            await main.seed_default_user()  # no exception


if __name__ == "__main__":
    unittest.main()
