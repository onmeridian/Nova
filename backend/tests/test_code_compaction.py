"""Summarizing long Nova Code sessions."""

import asyncio
import json
import unittest
from unittest.mock import patch

from nova.code import history as history_mod
from nova.code.protocol import Envelope
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.code.store import MemoryStore
from nova.llm.policy import ResolvedModel


def turn(n, size=10):
    call = {"id": f"c{n}", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"a"}'}}
    return [{"role": "user", "content": f"question {n} " + "x" * size},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": f"c{n}", "content": '{"ok": true}'},
            {"role": "assistant", "content": f"answer {n}"}]


async def summarize(messages, tools, on_text=None):
    return {"content": "SHORT VERSION", "tool_calls": [], "total_tokens": 5}


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def test_threshold_is_three_quarters_of_the_window(self):
        history = [{"role": "user", "content": "x" * 3000}]
        self.assertEqual(history_mod.estimate_tokens(history), 750)
        self.assertFalse(history_mod.needs_compaction(history, 1000))
        self.assertTrue(history_mod.needs_compaction(history, 999))
        picture = [{"role": "user", "content": [{"type": "image_ref", "image_id": "i"}]}]
        self.assertEqual(history_mod.estimate_tokens(picture), 1500)

    async def test_the_last_four_turns_stay_whole(self):
        history = [m for n in range(7) for m in turn(n)]
        compacted = await history_mod.compact(history, summarize)
        self.assertEqual(compacted[0], {"role": "user",
                                        "content": "Summary of the earlier conversation:\nSHORT VERSION"})
        self.assertEqual(compacted[1:], history[3 * 4:])

    async def test_nothing_older_or_a_failed_call_means_no_change(self):
        self.assertIsNone(await history_mod.compact([m for n in range(4) for m in turn(n)], summarize))
        history = [m for n in range(7) for m in turn(n)]
        kept = [dict(m) for m in history]

        async def broken(messages, tools, on_text=None):
            raise RuntimeError("no")

        async def empty(messages, tools, on_text=None):
            return {"content": "", "tool_calls": [], "total_tokens": 0}

        self.assertIsNone(await history_mod.compact(history, broken))
        self.assertIsNone(await history_mod.compact(history, empty))
        self.assertEqual(history, kept)


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = SessionHub()
        self.session = self.hub.create("alice", "demo")
        self.events, self.seen = [], []
        self.hub.subscribe(self.session.id, "ui", self.events.append)
        self.store = MemoryStore()

        async def llm(messages, tools, on_text=None):
            if not tools:
                return await summarize(messages, tools)
            self.seen.append(messages)
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        self.llm = llm
        self.runtime = SessionRuntime(self.hub, llm=llm, store=self.store)

    async def send(self, text, **payload):
        before = sum(e.type.value == "turn.stored" for e in self.events)
        self.runtime.on_event(self.session, Envelope(v=1, type="user.message", session_id=self.session.id,
                                                     payload={"text": text, **payload}), "ui")
        for _ in range(300):
            if sum(e.type.value == "turn.stored" for e in self.events) > before:
                return
            await asyncio.sleep(0.01)
        self.fail([e.type.value for e in self.events])

    async def six_turns(self):
        for n in range(6):
            await self.send(f"message {n}")

    def compacted(self):
        return [e.payload for e in self.events if e.type.value == "session.compacted"]

    async def test_compact_on_demand_then_restart_starts_at_the_summary(self):
        await self.six_turns()
        await self.send("/compact", compact=True)
        self.assertEqual(self.compacted(), [{"summary": "SHORT VERSION"}])
        restarted = SessionRuntime(self.hub, llm=self.llm, store=self.store)
        restarted.load_history(self.session.id, await self.store.list_turns(self.session.id))
        history = restarted._state(self.session.id).history
        self.assertTrue(history[0]["content"].startswith("Summary of the earlier conversation:"))
        self.assertEqual([m["content"] for m in history if m["role"] == "user"][1:],
                         [f"message {n}" for n in range(2, 6)])

    async def test_rewinding_past_the_summary_restores_the_originals(self):
        await self.six_turns()
        await self.send("/compact", compact=True)
        turns = await self.store.list_turns(self.session.id)
        await self.store.delete_turns_from(self.session.id, turns[-1].index)
        self.runtime.load_history(self.session.id, await self.store.list_turns(self.session.id))
        users = [m["content"] for m in self.runtime._state(self.session.id).history if m["role"] == "user"]
        self.assertEqual(users, [f"message {n}" for n in range(6)])

    async def test_a_long_session_is_summarized_before_the_next_message(self):
        async def small_window(owner, stored):
            return ResolvedModel(id="nova:openai:x", label="x", provider="openai", name="x", source="nova",
                                 context_window=100)

        await self.six_turns()
        with patch("nova.code.runtime._model_for", small_window):
            await self.send("one more " + "y" * 400)
        self.assertEqual(len(self.compacted()), 1)
        self.assertIn("SHORT VERSION", json.dumps(self.seen[-1]))
        self.assertNotIn("message 0", json.dumps(self.seen[-1]))

    async def test_a_failed_summary_says_it_failed(self):
        async def llm(messages, tools, on_text=None):
            if not tools:
                raise RuntimeError("down")
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        self.runtime.llm = llm
        await self.six_turns()
        await self.send("/compact", compact=True)
        done = [e.payload for e in self.events if e.type.value == "run.done"][-1]
        self.assertIn("Couldn't summarize", done["message"])

    async def test_compact_with_little_history_says_so(self):
        await self.send("hello")
        await self.send("/compact", compact=True)
        self.assertEqual(self.compacted(), [])
        self.assertEqual(len(self.seen), 1)  # /compact never runs the agent


if __name__ == "__main__":
    unittest.main()
