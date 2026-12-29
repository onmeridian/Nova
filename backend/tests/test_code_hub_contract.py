"""The session hub contract, run against the in-memory hub and the Redis hub (two Redis hubs = two copies)."""

import time
import unittest
from datetime import datetime, timedelta, timezone

from nova.code.protocol import Envelope, MessageType
from nova.code.sessions import CodeSession, RoleTaken, SessionHub, SessionLimitReached
from tests.redis_testing import RedisTestCase

ALICE = "alice"


def env(session_id, kind=MessageType.AGENT_DELTA, **payload):
    return Envelope(v=1, type=kind, session_id=session_id, payload=payload)


def wait_for(check, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return check()


class HubContract:
    """Each test once; make_hub() builds the hub under test."""

    def make_hub(self, **kwargs):
        raise NotImplementedError

    def setUp(self):
        super().setUp()
        self.hub = self.make_hub()
        self.s = self.hub.create(ALICE, "billing")

    def test_publish_assigns_increasing_seq_and_replays_by_role(self):
        a = self.hub.publish(self.s.id, env(self.s.id, n=1), to="ui")
        b = self.hub.publish(self.s.id, env(self.s.id, MessageType.TOOL_REQUEST, n=2), to="driver")
        c = self.hub.publish(self.s.id, env(self.s.id, n=3), to="all")
        self.assertEqual([a.seq, b.seq, c.seq], [a.seq, a.seq + 1, a.seq + 2])
        ui, _ = self.hub.replay(self.s.id, 0, "ui")
        driver, _ = self.hub.replay(self.s.id, 0, "driver")
        self.assertEqual([e.payload["n"] for e in ui], [1, 3])
        self.assertEqual([e.payload["n"] for e in driver], [2, 3])
        self.assertEqual([e.payload["n"] for e in self.hub.replay(self.s.id, a.seq, "ui")[0]], [3])
        self.assertEqual(self.hub.current_seq(self.s.id), c.seq)

    def test_buffer_false_is_live_only(self):
        got = []
        unsubscribe = self.hub.subscribe(self.s.id, "ui", got.append)
        self.addCleanup(unsubscribe)
        self.hub.publish(self.s.id, env(self.s.id, n=1), to="ui", buffer=False)
        self.assertTrue(wait_for(lambda: len(got) == 1))
        self.assertEqual(self.hub.replay(self.s.id, 0, "ui")[0], [])

    def test_replay_limits_keep_newest(self):
        hub = self.make_hub(buffer_events=50)
        s = hub.create(ALICE, "w")
        for n in range(51):
            hub.publish(s.id, env(s.id, n=n), to="ui")
        events, truncated = hub.replay(s.id, 0, "ui")
        self.assertEqual(len(events), 50)
        self.assertEqual(events[-1].payload["n"], 50)
        self.assertTrue(truncated)

    def test_reseed_changes_epoch_and_keeps_counting(self):
        last = self.hub.publish(self.s.id, env(self.s.id, n=1), to="ui")
        before = self.hub.epoch(self.s.id)
        after = self.hub.reseed(self.s.id, [env(self.s.id, n=9)])
        self.assertNotEqual(before, after)
        self.assertEqual(self.hub.epoch(self.s.id), after)
        events, _ = self.hub.replay(self.s.id, 0, "ui")
        self.assertEqual([e.payload["n"] for e in events], [9])
        self.assertGreater(events[0].seq, last.seq)

    def test_exclusive_driver_refused_while_one_is_connected(self):
        first = self.hub.subscribe(self.s.id, "driver", lambda e: None, exclusive=True)
        self.assertTrue(self.hub.has_role(self.s.id, "driver"))
        with self.assertRaises(RoleTaken):
            self.hub.subscribe(self.s.id, "driver", lambda e: None, exclusive=True)
        first()
        self.assertFalse(self.hub.has_role(self.s.id, "driver"))
        again = self.hub.subscribe(self.s.id, "driver", lambda e: None, exclusive=True)
        again()

    def test_turn_lock_is_exclusive_and_released_by_owner_only(self):
        self.assertTrue(self.hub.try_lock_turn(self.s.id, "t1"))
        self.assertFalse(self.hub.try_lock_turn(self.s.id, "t2"))
        self.assertTrue(self.hub.turn_locked(self.s.id))
        self.hub.unlock_turn(self.s.id, "t2")  # not the holder: nothing happens
        self.assertTrue(self.hub.turn_locked(self.s.id))
        self.hub.unlock_turn(self.s.id, "t1")
        self.assertFalse(self.hub.turn_locked(self.s.id))
        self.assertTrue(self.hub.try_lock_turn(self.s.id, "t2"))
        self.hub.unlock_turn(self.s.id, "t2")

    def test_open_session_cap_counts_only_active_sessions(self):
        hub = self.make_hub(max_per_owner=3, idle_ttl=timedelta(seconds=1))
        for _ in range(3):
            hub.create("carol", "w")
        with self.assertRaises(SessionLimitReached):
            hub.create("carol", "w")
        time.sleep(1.3)
        hub.create("carol", "w")


class MemoryHubTests(HubContract, unittest.TestCase):
    def make_hub(self, **kwargs):
        return SessionHub(**kwargs)

    def test_memory_hub_is_not_shared(self):
        self.assertFalse(self.hub.shared)
        unwatch = self.hub.watch(self.s.id)
        unwatch()


class RedisHubTests(HubContract, RedisTestCase):
    def make_hub(self, **kwargs):
        from nova.code.redis_hub import RedisSessionHub

        hub = RedisSessionHub(prefix=self.prefix, url=self.url, **kwargs)
        self.addCleanup(hub.close)
        return hub

    def test_redis_hub_is_shared(self):
        self.assertTrue(self.hub.shared)

    def test_event_published_on_one_copy_reaches_subscriber_on_other(self):
        other = self.make_hub()
        other.restore(self.s, [])
        got = []
        unsubscribe = other.subscribe(self.s.id, "ui", got.append)
        self.addCleanup(unsubscribe)
        sent = self.hub.publish(self.s.id, env(self.s.id, n=7), to="ui")
        self.assertTrue(wait_for(lambda: len(got) == 1))
        self.assertEqual((got[0].seq, got[0].payload["n"]), (sent.seq, 7))

    def test_remote_listener_gets_only_other_copies_entries_with_origin(self):
        other = self.make_hub()
        other.restore(self.s, [])
        remote_here, remote_there = [], []
        self.hub.add_remote_listener(lambda sid, e, origin: remote_here.append((sid, e.payload["n"], origin)))
        other.add_remote_listener(lambda sid, e, origin: remote_there.append((sid, e.payload["n"], origin)))
        self.addCleanup(self.hub.watch(self.s.id))
        self.addCleanup(other.watch(self.s.id))
        time.sleep(0.2)
        self.hub.publish(self.s.id, env(self.s.id, MessageType.TOOL_RESULT, n=1), to="ui", origin="driver")
        other.publish(self.s.id, env(self.s.id, MessageType.APPROVAL_DECISION, n=2), to="ui", origin="ui")
        self.assertTrue(wait_for(lambda: remote_here and remote_there))
        time.sleep(0.2)
        self.assertEqual(remote_here, [(self.s.id, 2, "ui")])
        self.assertEqual(remote_there, [(self.s.id, 1, "driver")])

    def test_watch_delivers_without_local_socket(self):
        other = self.make_hub()
        other.restore(self.s, [])
        seen = []
        other.add_remote_listener(lambda sid, e, origin: seen.append(e.payload["n"]))
        unwatch = other.watch(self.s.id)
        time.sleep(0.2)
        self.hub.publish(self.s.id, env(self.s.id, n=5), to="driver")
        self.assertTrue(wait_for(lambda: seen == [5]))
        unwatch()

    def test_presence_expires_when_a_copy_dies(self):
        dying = self.make_hub(presence_ttl=1, heartbeat=0.3)
        dying.restore(self.s, [])
        dying.subscribe(self.s.id, "driver", lambda e: None, exclusive=True)
        self.assertTrue(self.hub.has_role(self.s.id, "driver"))
        dying.close(abandon=True)  # no unsubscribe, no more heartbeats: like a killed process
        self.assertTrue(wait_for(lambda: not self.hub.has_role(self.s.id, "driver"), timeout=4))
        self.hub.subscribe(self.s.id, "driver", lambda e: None, exclusive=True)()

    def test_restore_keeps_a_live_stream(self):
        sent = self.hub.publish(self.s.id, env(self.s.id, n=1), to="ui")
        epoch = self.hub.epoch(self.s.id)
        other = self.make_hub()
        other.restore(self.s, [env(self.s.id, n=99)])
        self.assertEqual(other.epoch(self.s.id), epoch)
        self.assertEqual([e.payload["n"] for e in other.replay(self.s.id, 0, "ui")[0]], [1])
        self.assertEqual(other.current_seq(self.s.id), sent.seq)
        self.assertEqual(other.get(self.s.id, ALICE).id, self.s.id)

    def test_lost_redis_state_restores_from_store(self):
        self.hub.publish(self.s.id, env(self.s.id, n=1), to="ui")
        old_epoch = self.hub.epoch(self.s.id)
        self.raw.delete(*self.raw.scan_iter(f"{self.prefix}*"))  # Redis restarted without its data
        self.assertIsNone(self.hub.get(self.s.id, ALICE))
        restored = self.hub.restore(CodeSession(id=self.s.id, owner_id=ALICE, workspace="billing", mode="act",
                                                created=datetime.now(timezone.utc)), [env(self.s.id, n=2)])
        self.assertEqual(restored.id, self.s.id)
        self.assertNotEqual(self.hub.epoch(self.s.id), old_epoch)
        self.assertEqual([e.payload["n"] for e in self.hub.replay(self.s.id, 0, "ui")[0]], [2])

    def test_stream_stays_short(self):
        for i in range(700):
            self.hub.publish(self.s.id, env(self.s.id, n=i), to="ui", buffer=False)
        self.assertLess(self.raw.xlen(f"{self.prefix}s:{self.s.id}:stream"), 400)

    def test_restore_after_lost_data_numbers_new_events_above_old_ones(self):
        old = [self.hub.publish(self.s.id, env(self.s.id, n=i), to="ui").seq for i in range(3)]
        self.raw.delete(*self.raw.scan_iter(f"{self.prefix}*"))  # Redis restarted without its data
        self.hub.restore(CodeSession(id=self.s.id, owner_id=ALICE, workspace="billing", mode="act",
                                     created=datetime.now(timezone.utc)), [env(self.s.id, n=9)])
        new = self.hub.publish(self.s.id, env(self.s.id, n=10), to="ui")
        self.assertGreater(new.seq, max(old))  # an open page (it skips seq <= what it saw) still shows it
        self.assertEqual([e.payload["n"] for e in self.hub.replay(self.s.id, 0, "ui")[0]], [9, 10])
        self.assertFalse(self.hub.replay(self.s.id, 0, "ui")[1])

    def test_failed_reader_start_is_retried(self):
        import redis
        from unittest import mock

        other = self.make_hub()
        other.restore(self.s, [])
        with mock.patch.object(other.redis, "xrevrange", side_effect=redis.ConnectionError("down")):
            with self.assertRaises(redis.ConnectionError):
                other.watch(self.s.id)
        seen = []
        other.add_remote_listener(lambda sid, e, origin: seen.append(e.payload["n"]))
        self.addCleanup(other.watch(self.s.id))  # a later watch starts the reader for real
        time.sleep(0.2)
        self.hub.publish(self.s.id, env(self.s.id, n=4), to="ui")
        self.assertTrue(wait_for(lambda: seen == [4]))

    def test_heartbeat_keeps_the_connection_list_alive(self):
        hub = self.make_hub(heartbeat=0.2)
        hub.restore(self.s, [])
        self.addCleanup(hub.subscribe(self.s.id, "driver", lambda e: None, exclusive=True))
        conn = f"{self.prefix}s:{self.s.id}:conn"
        self.raw.expire(conn, 2)  # as if the 24 h since the subscribe had nearly run out
        self.assertTrue(wait_for(lambda: self.raw.ttl(conn) > 60, timeout=3))

    def test_every_key_has_a_ttl(self):
        self.hub.subscribe(self.s.id, "ui", lambda e: None)
        self.hub.try_lock_turn(self.s.id, "t1")
        self.hub.publish(self.s.id, env(self.s.id, n=1), to="ui")
        keys = list(self.raw.scan_iter(f"{self.prefix}*"))
        self.assertTrue(keys)
        for key in keys:
            self.assertGreater(self.raw.pttl(key), 0, key)


if __name__ == "__main__":
    unittest.main()
