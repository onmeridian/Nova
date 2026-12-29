"""Turn limits, token budgets, the repeated-failure stop and the usage event."""

import asyncio
import unittest
from datetime import datetime, timezone
from unittest import mock

from nova.code import usage as usage_mod
from nova.code.protocol import Envelope
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.code.store import MemoryStore, TurnRecord
from nova.settings import settings
from tests.redis_testing import RedisTestCase
from tests.test_code_agent import FakeLLM, Harness, call


def env(sid, kind, **payload):
    return Envelope(v=1, type=kind, session_id=sid, payload=payload)


class AgentLimitTests(unittest.TestCase):
    def test_twelve_model_calls_stop_the_turn(self):
        h = Harness(files={"a.py": "x"})
        llm = FakeLLM(*[("", [call("read_file", {"path": "a.py"}, id=f"c{i}")]) for i in range(20)])
        self.assertEqual(h.run(llm, max_model_calls=12), "max_model_calls")
        self.assertEqual(len(llm.seen), 12)

    def test_forty_tool_calls_stop_the_turn(self):
        h = Harness(files={"a.py": "x"})
        batch = [call("read_file", {"path": "a.py"}, id=f"c{i}") for i in range(15)]
        llm = FakeLLM(*[("", [dict(c, id=f"{n}-{c['id']}") for c in batch]) for n in range(5)])
        self.assertEqual(h.run(llm, max_tool_calls=40), "max_tool_calls")
        self.assertEqual(len(h.tool_calls), 40)

    def test_turn_token_budget(self):
        h = Harness(files={"a.py": "x"})
        llm = FakeLLM(*[("", [call("read_file", {"path": "a.py"}, id=f"c{i}")]) for i in range(10)], tokens=600)
        self.assertEqual(h.run(llm, token_budget=1000), "turn_tokens")
        self.assertEqual(len(llm.seen), 2)

    def test_repeated_failure_stops_after_three_identical_failures(self):
        h = Harness()
        missing = call("read_file", {"path": "nope.py"})
        llm = FakeLLM(*[("", [dict(missing, id=f"c{i}")]) for i in range(10)])
        self.assertEqual(h.run(llm), "repeated_failure")
        self.assertEqual(len(h.tool_calls), 3)

    def test_different_arguments_reset_the_failure_count(self):
        h = Harness()
        a, b = call("read_file", {"path": "a.py"}), call("read_file", {"path": "b.py"})
        replies = [("", [dict(x, id=f"c{i}")]) for i, x in enumerate([a, a, b, a, a, b])] + [("gave up", [])]
        self.assertEqual(h.run(FakeLLM(*replies)), "completed")

    def test_check_budget_runs_before_every_model_call(self):
        h = Harness(files={"a.py": "x"})
        calls = []
        llm = FakeLLM(*[("", [call("read_file", {"path": "a.py"}, id=f"c{i}")]) for i in range(5)])

        def check():
            calls.append(len(llm.seen))
            return "daily_tokens" if len(llm.seen) == 2 else None

        self.assertEqual(h.run(llm, check_budget=check), "daily_tokens")
        self.assertEqual(calls, [0, 1, 2])


class DailyUsageTests(unittest.TestCase):
    def test_daily_budget_resets_at_utc_midnight(self):
        usage = usage_mod.DailyUsage()
        late = datetime(2026, 12, 24, 23, 59, 59, tzinfo=timezone.utc)
        early = datetime(2026, 12, 25, 0, 0, 1, tzinfo=timezone.utc)
        self.assertEqual(usage.add("alice", 100, now=late), 100)
        self.assertEqual(usage.today("alice", now=late), 100)
        self.assertEqual(usage.today("alice", now=early), 0)
        self.assertEqual(usage.add("alice", 5, now=early), 5)
        self.assertEqual(usage.today("bob", now=late), 0)


class DailyUsageRedisTests(RedisTestCase):
    async def test_daily_usage_shared_by_two_copies(self):
        a = usage_mod.DailyUsage(url=self.url, prefix=self.prefix)
        b = usage_mod.DailyUsage(url=self.url, prefix=self.prefix)
        a.add("alice", 40)
        self.assertEqual(b.add("alice", 2), 42)
        self.assertEqual(a.today("alice"), 42)
        key = next(iter(self.raw.scan_iter(f"{self.prefix}usage:alice:*")))
        self.assertGreater(self.raw.ttl(key), 47 * 3600)


class RuntimeBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = SessionHub()
        self.session = self.hub.create("alice", "demo")
        self.sid = self.session.id
        self.ui = []
        self.hub.subscribe(self.sid, "ui", self.ui.append)
        self.store = MemoryStore()
        self.usage = usage_mod.DailyUsage()
        patcher = mock.patch.object(usage_mod, "get_usage", return_value=self.usage)
        patcher.start()
        self.addCleanup(patcher.stop)

    def runtime(self, llm):
        return SessionRuntime(self.hub, llm=llm, store=self.store)

    async def until(self, check, timeout=3.0):
        for _ in range(int(timeout / 0.01)):
            if check():
                return
            await asyncio.sleep(0.01)
        self.fail("not met: " + str([e.type.value for e in self.ui]))

    def of(self, kind):
        return [e.payload for e in self.ui if e.type.value == kind]

    async def store_turn(self, tokens):
        await self.store.save_turn(TurnRecord(id="t0", session_id=self.sid, owner_id="alice", index=0,
                                              user_text="old", mode="act", messages=[], events=[],
                                              stop_reason="completed", tokens=tokens,
                                              started_at=datetime.now(timezone.utc)))

    async def test_session_budget_refuses_new_message_without_model_call_or_stored_turn(self):
        await self.store_turn(2_000_000)
        llm = FakeLLM(("never", []))
        rt = self.runtime(llm)
        rt.on_event(self.session, env(self.sid, "user.message", text="hi"), "ui")
        await self.until(lambda: self.of("error"))
        self.assertEqual(self.of("error")[0]["message"],
                         "Stopped: this session has used its 2,000,000 tokens. Start a new session.")
        await asyncio.sleep(0.05)
        self.assertEqual(llm.seen, [])
        self.assertEqual(len(await self.store.list_turns(self.sid)), 1)
        self.assertFalse(rt.is_running(self.sid))

    async def test_daily_budget_refuses_new_message(self):
        self.usage.add("alice", 5_000_000)
        llm = FakeLLM(("never", []))
        self.runtime(llm).on_event(self.session, env(self.sid, "user.message", text="hi"), "ui")
        await self.until(lambda: self.of("error"))
        self.assertEqual(self.of("error")[0]["message"],
                         "Stopped: you've used today's 5,000,000 tokens. The limit resets at 00:00 UTC.")
        self.assertEqual(llm.seen, [])

    async def test_limit_stop_names_the_limit(self):
        llm = FakeLLM(*[("", [call("list_dir", {"path": f"d{i}"}, id=f"c{i}")]) for i in range(20)], tokens=1)
        with mock.patch.object(settings, "NOVA_CODE_MAX_MODEL_CALLS", 12):
            self.runtime(llm).on_event(self.session, env(self.sid, "user.message", text="loop"), "ui")
            await self.until(lambda: self.of("run.done"))
        done = self.of("run.done")[0]
        self.assertEqual(done["reason"], "max_model_calls")
        self.assertEqual(done["message"], "Stopped: this turn reached its limit of 12 model calls.")

    async def test_daily_budget_counts_digest_and_commit_calls(self):
        llm = FakeLLM(("answer", []), tokens=7)
        rt = self.runtime(llm)
        rt.on_event(self.session, env(self.sid, "user.message", text="hi"), "ui")
        await self.until(lambda: self.of("usage"))
        self.assertEqual(self.usage.today("alice"), 7)
        # a commit suggestion's tokens count too (it needs a driver: answer git.diff by hand)
        self.hub.subscribe(self.sid, "driver", lambda e: rt.on_event(
            self.session, env(self.sid, "tool.result", call_id=e.payload["call_id"], ok=True,
                              data={"diff": "diff --git a/x b/x\n+1\n"}), "driver"))
        rt.on_event(self.session, env(self.sid, "code.commit.suggest"), "ui")
        await self.until(lambda: self.of("code.commit.suggestion"))
        self.assertEqual(self.usage.today("alice"), 14)

    async def test_usage_event_is_live_only_and_correct(self):
        await self.store_turn(1000)
        llm = FakeLLM(("answer", []), tokens=3420)
        self.usage.add("alice", 37_580)
        self.runtime(llm).on_event(self.session, env(self.sid, "user.message", text="hi"), "ui")
        await self.until(lambda: self.of("usage"))
        usage = self.of("usage")[0]
        stored = self.of("turn.stored")[0]
        self.assertEqual(usage, {"turn_id": stored["turn_id"], "turn_tokens": 3420, "session_tokens": 4420,
                                 "today_tokens": 41_000, "daily_limit": 5_000_000})
        self.assertEqual(stored["tokens"], 3420)
        replayed, _ = self.hub.replay(self.sid, 0, "ui")
        self.assertNotIn("usage", [e.type.value for e in replayed])


class DigestCapTests(unittest.TestCase):
    def test_digest_calls_do_not_count_toward_model_cap(self):
        from nova.code.agent import run_turn

        agent_llm = FakeLLM(*[("", [call("nova_read", {"path": "doc.pdf"}, id=f"c{i}")]) for i in range(10)])
        digest_calls = []

        async def call_tool(op, args, call_id=None):
            for _ in range(5):  # the scratchbook summarising a document calls the model itself
                digest_calls.append(await agent_llm.__class__(("{}", []))([], []))
            return {"ok": True, "data": {"text": "summary"}}

        async def approve(kind, details):
            return True

        reason = asyncio.run(run_turn(history=[], user_text="read", mode="act", workspace="w", llm=agent_llm,
                                      call_tool=call_tool, ask_approval=approve, emit=lambda k, p: None,
                                      max_model_calls=3))
        self.assertEqual(reason, "max_model_calls")
        self.assertEqual(len(agent_llm.seen), 3)
        self.assertEqual(len(digest_calls), 15)


if __name__ == "__main__":
    unittest.main()
