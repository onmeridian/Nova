"""Nova's live trace and run cancellation shared by several backend copies through Redis."""

import asyncio
import json
import unittest
from unittest import mock

from nova.observability.logger import user_id_ctx
from nova.orchestration import cancellation, trace
from nova.orchestration.cancellation import RunCancellationRegistry
from nova.orchestration.trace import TraceManager
from nova.settings import settings
from nova.storage import redis as nova_redis
from tests.redis_testing import RedisTestCase

ALICE, BOB = "alice", "bob"


class SharedCase(RedisTestCase):
    async def asyncSetUp(self):
        for patcher in (mock.patch.object(settings, "REDIS_URL", self.url),
                        mock.patch.object(trace, "PREFIX", self.prefix),
                        mock.patch.object(cancellation, "PREFIX", self.prefix)):
            patcher.start()
            self.addCleanup(patcher.stop)
        nova_redis.reset_clients()
        self.addCleanup(nova_redis.reset_clients)

    async def subscribed(self, channel):
        for _ in range(300):
            if self.raw.pubsub_numsub(channel)[0][1] >= 1:
                return
            await asyncio.sleep(0.01)
        self.fail(f"nobody subscribed to {channel}")

    def emit_as(self, user, trace_id, data):
        token = user_id_ctx.set(user)
        try:
            TraceManager.emit(trace_id, data)
        finally:
            user_id_ctx.reset(token)

    async def collect(self, user, trace_id, emit, wait=0.3):
        """A trace socket's view: what TraceManager.listen delivers while emit() runs."""
        got = []
        task = asyncio.create_task(TraceManager.listen(trace_id, got.append, user_id=user))
        await self.subscribed(f"{self.prefix}trace:{user}:{trace_id}")
        emit()
        await asyncio.sleep(wait)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        return got


class TraceTests(SharedCase):
    async def test_trace_event_from_other_copy_reaches_socket(self):
        # The emitting copy has no local subscriber; the socket listens on another copy.
        got = await self.collect(ALICE, "t1", lambda: self.emit_as(ALICE, "t1", {"node": "planner"}))
        self.assertEqual(got, [{"node": "planner"}])

    async def test_trace_event_delivered_once_on_same_copy(self):
        local = []
        sub = TraceManager.register("t2", local.append, user_id=ALICE)  # an old-style local listener
        self.addCleanup(TraceManager.unregister, "t2", sub, user_id=ALICE)
        got = await self.collect(ALICE, "t2", lambda: self.emit_as(ALICE, "t2", {"n": 1}))
        self.assertEqual(got, [{"n": 1}])
        self.assertEqual(local, [{"n": 1}])

    async def test_trace_scoped_to_user(self):
        got = await self.collect(ALICE, "t3", lambda: self.emit_as(BOB, "t3", {"secret": True}))
        self.assertEqual(got, [])

    async def test_published_event_names_the_copy(self):
        pubsub = self.raw.pubsub()
        pubsub.subscribe(f"{self.prefix}trace:{ALICE}:t4")
        pubsub.get_message(timeout=1)
        self.emit_as(ALICE, "t4", {"x": 1})
        message = pubsub.get_message(timeout=2)
        pubsub.close()
        body = json.loads(message["data"])
        self.assertEqual(body["event"], {"x": 1})
        self.assertEqual(body["copy"], nova_redis.COPY_ID)


class CancelTests(SharedCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await RunCancellationRegistry.start_cancel_listener()
        self.addAsyncCleanup(RunCancellationRegistry.stop_cancel_listener)
        await self.subscribed(f"{self.prefix}cancel")

    async def test_cancel_on_copy_a_stops_run_registered_on_b(self):
        handle = RunCancellationRegistry.register("run1", user_id=ALICE)
        self.addCleanup(RunCancellationRegistry.unregister, handle)
        self.assertIsNotNone(self.raw.get(f"{self.prefix}run:{ALICE}:run1"))
        # copy A has no local handle for this run: hide B's handles while A cancels
        with mock.patch.object(RunCancellationRegistry, "_handles", {}):
            self.assertTrue(RunCancellationRegistry.cancel("run1", user_id=ALICE))
        for _ in range(100):
            if handle.is_cancelled():
                break
            await asyncio.sleep(0.01)
        self.assertTrue(handle.is_cancelled())

    async def test_cancel_unknown_run_is_not_active(self):
        self.assertFalse(RunCancellationRegistry.cancel("nope", user_id=ALICE))

    async def test_cancel_other_users_run_is_not_active(self):
        handle = RunCancellationRegistry.register("run2", user_id=ALICE)
        self.addCleanup(RunCancellationRegistry.unregister, handle)
        with mock.patch.object(RunCancellationRegistry, "_handles", {}):
            self.assertFalse(RunCancellationRegistry.cancel("run2", user_id=BOB))
        await asyncio.sleep(0.2)
        self.assertFalse(handle.is_cancelled())

    async def test_is_cancelled_sees_remote_cancel_without_listener(self):
        await RunCancellationRegistry.stop_cancel_listener()
        handle = RunCancellationRegistry.register("run3", user_id=ALICE)
        self.addCleanup(RunCancellationRegistry.unregister, handle)
        with mock.patch.object(RunCancellationRegistry, "_handles", {}):
            RunCancellationRegistry.cancel("run3", user_id=ALICE)
        self.assertTrue(RunCancellationRegistry.is_cancelled("run3", user_id=ALICE))
        self.assertGreater(self.raw.ttl(f"{self.prefix}cancel:{ALICE}:run3"), 3000)

    async def test_unregister_removes_run_key(self):
        handle = RunCancellationRegistry.register("run4", user_id=ALICE)
        RunCancellationRegistry.unregister(handle)
        self.assertIsNone(self.raw.get(f"{self.prefix}run:{ALICE}:run4"))
        self.assertFalse(RunCancellationRegistry.cancel("run4", user_id=ALICE))


class SharedTraceSocketTests(unittest.TestCase):
    """The real trace socket with REDIS_URL set: events come through Redis, once each."""

    from tests.test_trace_websocket import TraceWebSocketTests as _Base

    token = _Base.token
    emit = _Base.emit
    ticket = _Base.ticket

    def setUp(self):
        from tests.redis_testing import test_redis_url

        url = test_redis_url()
        if url is None:
            self.skipTest("no test Redis (set NOVA_CODE_TEST_REDIS_URL)")
        import redis as redis_lib

        self.prefix = f"t{__import__('uuid').uuid4().hex[:10]}:"
        self.raw = redis_lib.Redis.from_url(url, decode_responses=True)
        self.addCleanup(self.raw.close)
        for patcher in (mock.patch.object(settings, "REDIS_URL", url), mock.patch.object(trace, "PREFIX", self.prefix)):
            patcher.start()
            self.addCleanup(patcher.stop)
        nova_redis.reset_clients()
        self.addCleanup(nova_redis.reset_clients)
        self._Base.setUp(self)

    def test_shared_socket_gets_each_event_once(self):
        from tests.test_trace_websocket import ALICE as ALICE_ID

        channel = f"{self.prefix}trace:{ALICE_ID}:trace_test"
        with self.client.websocket_connect(f"/api/ws/trace/trace_test?ticket={self.ticket()}",
                                           headers={"Origin": "https://arena.example"}) as ws:
            for _ in range(300):
                if self.raw.pubsub_numsub(channel)[0][1] >= 1:
                    break
                __import__("time").sleep(0.01)
            self.assertEqual(TraceManager._listeners, {})  # no local listener as well as the Redis one
            self.emit({"n": 1})
            self.emit({"n": 2})
            self.assertEqual([ws.receive_json(), ws.receive_json()], [{"n": 1}, {"n": 2}])


    def test_socket_is_subscribed_before_it_opens(self):
        from tests.test_trace_websocket import ALICE as ALICE_ID

        from redis.asyncio.client import PubSub

        real_subscribe = PubSub.subscribe

        async def slow_subscribe(pubsub, *args, **kwargs):  # a slow Redis: the race is no longer luck
            await asyncio.sleep(0.5)
            return await real_subscribe(pubsub, *args, **kwargs)

        channel = f"{self.prefix}trace:{ALICE_ID}:trace_test"
        with mock.patch.object(PubSub, "subscribe", slow_subscribe), \
                self.client.websocket_connect(f"/api/ws/trace/trace_test?ticket={self.ticket()}",
                                              headers={"Origin": "https://arena.example"}) as ws:
            self.assertGreaterEqual(self.raw.pubsub_numsub(channel)[0][1], 1)  # a run started now loses nothing
            self.emit({"n": 1})
            self.assertEqual(ws.receive_json(), {"n": 1})


class TraceRedisDownTests(unittest.TestCase):
    """REDIS_URL set but Redis down: the trace socket still shows the runs of its own copy."""

    from tests.test_trace_websocket import TraceWebSocketTests as _Base

    token = _Base.token
    emit = _Base.emit
    ticket = _Base.ticket

    def setUp(self):
        patcher = mock.patch.object(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
        patcher.start()
        self.addCleanup(patcher.stop)
        nova_redis.reset_clients()
        self.addCleanup(nova_redis.reset_clients)
        self._Base.setUp(self)

    def test_local_events_still_arrive(self):
        with self.client.websocket_connect(f"/api/ws/trace/trace_test?ticket={self.ticket()}",
                                           headers={"Origin": "https://arena.example"}) as ws:
            self.emit({"n": 1})
            self.assertEqual(ws.receive_json(), {"n": 1})


class DisabledTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_paths_unchanged(self):
        with mock.patch.object(settings, "REDIS_URL", ""), \
                mock.patch.object(nova_redis, "get_redis", side_effect=AssertionError("no Redis")), \
                mock.patch.object(nova_redis, "get_async_redis", side_effect=AssertionError("no Redis")):
            got = []
            sub = TraceManager.register("d1", got.append, user_id=ALICE)
            token = user_id_ctx.set(ALICE)
            try:
                TraceManager.emit("d1", {"a": 1})
            finally:
                user_id_ctx.reset(token)
            TraceManager.unregister("d1", sub, user_id=ALICE)
            self.assertEqual(got, [{"a": 1}])
            handle = RunCancellationRegistry.register("d2", user_id=ALICE)
            self.assertTrue(RunCancellationRegistry.cancel("d2", user_id=ALICE))
            self.assertTrue(RunCancellationRegistry.is_cancelled("d2", user_id=ALICE))
            RunCancellationRegistry.unregister(handle)
            self.assertFalse(RunCancellationRegistry.cancel("d2", user_id=ALICE))
            await RunCancellationRegistry.start_cancel_listener()  # a no-op without Redis
            await RunCancellationRegistry.stop_cancel_listener()


if __name__ == "__main__":
    unittest.main()
