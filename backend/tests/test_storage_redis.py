import time
import unittest
from unittest import mock

from nova.settings import settings
from nova.storage import redis as nova_redis
from tests.redis_testing import RedisTestCase


class RedisClientTests(unittest.TestCase):
    def tearDown(self):
        nova_redis.reset_clients()

    def test_disabled_without_url(self):
        with mock.patch.object(settings, "REDIS_URL", ""):
            self.assertEqual(nova_redis.redis_url(), "")
            self.assertFalse(nova_redis.redis_enabled())
            self.assertFalse(nova_redis.redis_available())

    def test_settings_defaults(self):
        self.assertEqual(settings.NOVA_CODE_MAX_TOOL_CALLS, 40)
        self.assertEqual(settings.NOVA_CODE_MAX_MODEL_CALLS, 12)
        self.assertEqual(settings.NOVA_CODE_TURN_TOKENS, 200_000)
        self.assertEqual(settings.NOVA_CODE_SESSION_TOKENS, 2_000_000)
        self.assertEqual(settings.NOVA_CODE_DAILY_TOKENS, 5_000_000)
        self.assertIsInstance(settings.NOVA_CODE_MODELS, str)

    def test_available_false_for_dead_url(self):
        with mock.patch.object(settings, "REDIS_URL", "redis://127.0.0.1:1/0"):
            started = time.monotonic()
            self.assertTrue(nova_redis.redis_enabled())
            self.assertFalse(nova_redis.redis_available())
            self.assertLess(time.monotonic() - started, 2.5)


class RedisRoundTripTests(RedisTestCase):
    async def test_clients_talk_to_redis(self):
        with mock.patch.object(settings, "REDIS_URL", self.url):
            nova_redis.reset_clients()
            self.addCleanup(nova_redis.reset_clients)
            self.assertTrue(nova_redis.redis_available())
            nova_redis.get_redis().set(f"{self.prefix}k", "v", ex=60)
            self.assertEqual(await nova_redis.get_async_redis().get(f"{self.prefix}k"), "v")


if __name__ == "__main__":
    unittest.main()


class RedisOutageTests(unittest.TestCase):
    """With REDIS_URL pointing at a Redis that is down, the event loop must not stall on every call."""

    def setUp(self):
        patcher = mock.patch.object(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
        patcher.start()
        self.addCleanup(patcher.stop)
        nova_redis.reset_clients()
        self.addCleanup(nova_redis.reset_clients)

    def test_outage_costs_one_failed_call_then_fails_fast(self):
        from nova.auth.rate_limiter import RedisRateLimiter
        from nova.observability.logger import user_id_ctx
        from nova.orchestration.cancellation import RunCancellationRegistry
        from nova.orchestration.trace import TraceManager

        started = time.monotonic()
        token = user_id_ctx.set("alice")
        try:
            for i in range(10):  # every step of a Nova agent run emits a trace event
                TraceManager.emit("t-outage", {"step": i})
        finally:
            user_id_ctx.reset(token)
        limiter = RedisRateLimiter()  # the production client, as main.py builds it
        for _ in range(3):
            self.assertTrue(limiter.check_and_consume_detailed("k", 10, 60).allowed)
        for i in range(3):
            handle = RunCancellationRegistry.register(f"r{i}", user_id="alice")
            RunCancellationRegistry.cancel(f"r{i}", user_id="alice")
            RunCancellationRegistry.unregister(handle)
        self.assertLess(time.monotonic() - started, 3.5)
        quick = time.monotonic()
        self.assertFalse(nova_redis.redis_available())  # cooling down: no new probe
        self.assertLess(time.monotonic() - quick, 0.1)

    def test_shared_client_has_short_timeouts_and_no_retries(self):
        client = nova_redis.get_redis()
        kwargs = client.connection_pool.connection_kwargs
        self.assertLessEqual(kwargs["socket_connect_timeout"], 2)
        self.assertLessEqual(kwargs["socket_timeout"], 3)
        self.assertEqual(client.get_retry()._retries, 0)

    def test_cool_down_ends(self):
        client = nova_redis.get_redis()
        import redis
        with self.assertRaises((redis.ConnectionError, redis.TimeoutError)):
            client.ping()
        self.assertTrue(client.breaker.suspended())
        with mock.patch.object(nova_redis, "FAILURE_COOLDOWN_SECONDS", 0.0):
            client.breaker.trip(RuntimeError("x"))
        self.assertFalse(client.breaker.suspended())
