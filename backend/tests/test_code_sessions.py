"""Nova Code session hub: ownership, per-session seq, role-filtered replay, subscriptions."""

import threading
import unittest
from datetime import timedelta

from nova.code.protocol import Envelope, MessageType
from nova.code.sessions import REPLAY_BUFFER, SessionHub, SessionLimitReached

ALICE = "alice"
BOB = "bob"


def env(session_id, kind=MessageType.AGENT_DELTA, **payload):
    return Envelope(v=1, type=kind, session_id=session_id, payload=payload)


class SessionHubTests(unittest.TestCase):
    def setUp(self):
        self.hub = SessionHub()
        self.s = self.hub.create(ALICE, "billing")

    def test_create_and_owner_only_get(self):
        self.assertTrue(self.s.id.startswith("cs_"))
        self.assertEqual(len(self.s.id), 3 + 24)
        self.assertEqual(self.s.mode, "act")
        self.assertEqual(self.hub.get(self.s.id, ALICE), self.s)
        self.assertIsNone(self.hub.get(self.s.id, BOB))
        self.assertIsNone(self.hub.get("cs_missing", ALICE))

    def test_plan_mode_is_kept(self):
        self.assertEqual(self.hub.create(ALICE, "x", mode="plan").mode, "plan")

    def test_seq_increments_per_session(self):
        other = self.hub.create(ALICE, "web")
        self.assertEqual(self.hub.publish(self.s.id, env(self.s.id), to="all").seq, 1)
        self.assertEqual(self.hub.publish(self.s.id, env(self.s.id), to="all").seq, 2)
        self.assertEqual(self.hub.publish(other.id, env(other.id), to="all").seq, 1)

    def test_publish_does_not_mutate_the_input(self):
        original = env(self.s.id)
        stamped = self.hub.publish(self.s.id, original, to="all")
        self.assertIsNone(original.seq)
        self.assertEqual(stamped.seq, 1)
        self.assertEqual(stamped.id, original.id)

    def test_replay_after_seq(self):
        for _ in range(5):
            self.hub.publish(self.s.id, env(self.s.id), to="all")
        events, truncated = self.hub.replay(self.s.id, 2, "ui")
        self.assertEqual([e.seq for e in events], [3, 4, 5])
        self.assertFalse(truncated)

    def test_replay_filters_by_role(self):
        self.hub.publish(self.s.id, env(self.s.id, MessageType.TOOL_REQUEST), to="driver")
        self.hub.publish(self.s.id, env(self.s.id, MessageType.TOOL_RESULT), to="ui")
        self.hub.publish(self.s.id, env(self.s.id, MessageType.RUN_CANCEL), to="all")
        ui, _ = self.hub.replay(self.s.id, 0, "ui")
        driver, _ = self.hub.replay(self.s.id, 0, "driver")
        self.assertEqual([e.type for e in ui], [MessageType.TOOL_RESULT, MessageType.RUN_CANCEL])
        self.assertEqual([e.type for e in driver], [MessageType.TOOL_REQUEST, MessageType.RUN_CANCEL])

    def test_replay_older_than_buffer_is_flagged(self):
        for _ in range(REPLAY_BUFFER + 5):
            self.hub.publish(self.s.id, env(self.s.id), to="all")
        events, truncated = self.hub.replay(self.s.id, 0, "ui")
        self.assertEqual(len(events), REPLAY_BUFFER)
        self.assertEqual(events[0].seq, 6)
        self.assertTrue(truncated)
        # Asking from just before the oldest buffered event is complete, not truncated.
        events, truncated = self.hub.replay(self.s.id, 5, "ui")
        self.assertEqual(len(events), REPLAY_BUFFER)
        self.assertFalse(truncated)

    def test_replay_of_unknown_session_is_empty(self):
        self.assertEqual(self.hub.replay("cs_missing", 0, "ui"), ([], False))

    def test_subscribe_and_unsubscribe(self):
        got = []
        unsubscribe = self.hub.subscribe(self.s.id, "ui", got.append)
        self.hub.publish(self.s.id, env(self.s.id), to="ui")
        self.hub.publish(self.s.id, env(self.s.id), to="driver")
        self.hub.publish(self.s.id, env(self.s.id), to="all")
        self.assertEqual([e.seq for e in got], [1, 3])
        unsubscribe()
        self.hub.publish(self.s.id, env(self.s.id), to="all")
        self.assertEqual(len(got), 2)
        unsubscribe()  # second call is harmless

    def test_has_role(self):
        self.assertFalse(self.hub.has_role(self.s.id, "driver"))
        unsubscribe = self.hub.subscribe(self.s.id, "driver", lambda e: None)
        self.assertTrue(self.hub.has_role(self.s.id, "driver"))
        unsubscribe()
        self.assertFalse(self.hub.has_role(self.s.id, "driver"))

    def test_bad_target_is_rejected(self):
        with self.assertRaises(ValueError):
            self.hub.publish(self.s.id, env(self.s.id), to="everyone")

    def test_sessions_per_owner_are_capped(self):
        hub = SessionHub(max_per_owner=2)
        hub.create(ALICE, "a")
        hub.create(ALICE, "b")
        with self.assertRaises(SessionLimitReached):
            hub.create(ALICE, "c")
        hub.create(BOB, "a")

    def test_idle_sessions_without_subscribers_are_swept(self):
        hub = SessionHub(idle_ttl=timedelta(minutes=30))
        idle = hub.create(ALICE, "idle")
        watched = hub.create(ALICE, "watched")
        hub.subscribe(watched.id, "ui", lambda e: None)
        later = idle.created + timedelta(minutes=31)
        self.assertEqual(hub.sweep(now=later), 1)
        self.assertIsNone(hub.get(idle.id, ALICE))
        self.assertIsNotNone(hub.get(watched.id, ALICE))

    def test_activity_keeps_a_session_alive(self):
        hub = SessionHub(idle_ttl=timedelta(minutes=30))
        s = hub.create(ALICE, "busy")
        hub.publish(s.id, env(s.id), to="all", now=s.created + timedelta(minutes=20))
        self.assertEqual(hub.sweep(now=s.created + timedelta(minutes=40)), 0)
        self.assertEqual(hub.sweep(now=s.created + timedelta(minutes=51)), 1)

    def test_replay_buffer_is_bounded_by_bytes(self):
        hub = SessionHub(buffer_bytes=10_000)
        s = hub.create(ALICE, "big")
        for _ in range(20):
            hub.publish(s.id, env(s.id, blob="x" * 1_000), to="all")
        events, truncated = hub.replay(s.id, 0, "ui")
        self.assertLess(len(events), 20)
        self.assertTrue(truncated)
        self.assertEqual(events[-1].seq, 20)

    def test_concurrent_publishers_deliver_in_seq_order(self):
        got = []
        self.hub.subscribe(self.s.id, "ui", lambda e: got.append(e.seq))

        def burst():
            for _ in range(2_000):
                self.hub.publish(self.s.id, env(self.s.id), to="ui")

        threads = [threading.Thread(target=burst) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(got, sorted(got))
        self.assertEqual(len(got), 8_000)

    def test_publish_to_unknown_session_raises(self):
        with self.assertRaises(KeyError):
            self.hub.publish("cs_missing", env("cs_missing"), to="all")


    def test_unbuffered_events_get_a_seq_but_are_not_replayed(self):
        got = []
        self.hub.subscribe(self.s.id, "ui", got.append)
        first = self.hub.publish(self.s.id, env(self.s.id, text="a"), to="ui")
        quiet = self.hub.publish(self.s.id, env(self.s.id, text="b"), to="ui", buffer=False)
        last = self.hub.publish(self.s.id, env(self.s.id, text="c"), to="ui")
        self.assertEqual([first.seq, quiet.seq, last.seq], [1, 2, 3])
        self.assertEqual([e.seq for e in got], [1, 2, 3])  # live subscribers still get it
        events, truncated = self.hub.replay(self.s.id, 0, "ui")
        self.assertEqual(([e.seq for e in events], truncated), ([1, 3], False))


class SessionEpochTests(unittest.TestCase):
    def setUp(self):
        self.hub = SessionHub()

    def stored(self, sid, text):
        return Envelope(v=1, type=MessageType.USER_MESSAGE, session_id=sid, payload={"text": text})

    def test_epoch_changes_on_restore_and_reseed(self):
        s = self.hub.create("u1", "repo")
        first = self.hub.epoch(s.id)
        new = self.hub.reseed(s.id, [])
        self.assertNotEqual(first, new)
        self.assertEqual(self.hub.epoch(s.id), new)
        other = SessionHub()
        other.restore(s, [self.stored(s.id, "hi")])
        self.assertTrue(other.epoch(s.id))
        self.assertNotEqual(other.epoch(s.id), new)

    def test_reseed_replaces_buffer_and_keeps_counting(self):
        s = self.hub.create("u1", "repo")
        for i in range(3):
            self.hub.publish(s.id, env(s.id, text=str(i)), to="ui")
        self.hub.reseed(s.id, [self.stored(s.id, "kept")])
        events, truncated = self.hub.replay(s.id, 0, "ui")
        self.assertEqual([e.payload for e in events], [{"text": "kept"}])
        self.assertEqual(events[0].seq, 4)
        self.assertFalse(truncated)
        self.assertEqual(self.hub.publish(s.id, env(s.id), to="ui").seq, 5)

    def test_restore_keeps_the_id_owner_and_events(self):
        s = self.hub.create("u1", "repo")
        other = SessionHub(max_per_owner=0)  # restoring never counts against the cap
        other.restore(s, [self.stored(s.id, "a"), self.stored(s.id, "b")], hidden=2)
        self.assertEqual(other.get(s.id, "u1").workspace, "repo")
        self.assertIsNone(other.get(s.id, "u2"))
        events, _ = other.replay(s.id, 0, "ui")
        self.assertEqual(events[0].payload, {"notice": "Earlier turns aren't shown (2 hidden)"})
        self.assertEqual([e.payload.get("text") for e in events[1:]], ["a", "b"])
        self.assertEqual([e.seq for e in events], [1, 2, 3])

    def test_restore_of_a_live_session_changes_nothing(self):
        s = self.hub.create("u1", "repo")
        epoch = self.hub.epoch(s.id)
        self.hub.restore(s, [self.stored(s.id, "a")])
        self.assertEqual((self.hub.epoch(s.id), self.hub.replay(s.id, 0, "ui")[0]), (epoch, []))


if __name__ == "__main__":
    unittest.main()
