"""NOVA.md, the live to-do list and auto-accept edits."""

import json
import unittest

from nova.code.agent import run_turn
from nova.code.protocol import MessageType
from nova.code.tools import TOOL_NAMES, system_prompt


def call(name, **args):
    return {"id": f"c_{name}", "name": name, "arguments": args, "raw_arguments": json.dumps(args)}


class Harness:
    def __init__(self, *replies, files=None):
        self.replies = list(replies) + [{"content": "done", "tool_calls": [], "total_tokens": 1}]
        self.files = files or {}
        self.events, self.asked, self.ops, self.messages = [], [], [], []

    async def llm(self, messages, tools, on_text=None):
        self.messages.append([dict(m) for m in messages])
        return self.replies.pop(0)

    async def call_tool(self, op, args, call_id=None):
        self.ops.append(op)
        if op == "read_file":
            if args["path"] not in self.files:
                return {"ok": False, "error": {"code": "not_found", "message": "missing"}}
            return {"ok": True, "data": {"content": self.files[args["path"]], "sha256": "s"}}
        return {"ok": True, "data": {"sha256": "n", "exit_code": 0}}

    async def ask(self, kind, details):
        self.asked.append(kind)
        return True

    async def run(self, mode="act", **kwargs):
        history = []
        reason = await run_turn(history=history, user_text="go", mode=mode, workspace="w", llm=self.llm,
                                call_tool=self.call_tool, ask_approval=self.ask,
                                emit=lambda kind, payload: self.events.append((kind, payload)), **kwargs)
        return reason, history

    def of(self, kind):
        return [p for k, p in self.events if k == kind]


def reply(*calls):
    return {"content": "", "tool_calls": list(calls), "total_tokens": 1}


class InstructionsTests(unittest.IsolatedAsyncioTestCase):
    async def test_instructions_are_in_the_system_message(self):
        h = Harness()
        await h.run(instructions="Always use tabs.")
        self.assertIn("Always use tabs.", h.messages[0][0]["content"])
        self.assertIn("NOVA.md", h.messages[0][0]["content"])

    def test_no_instructions_no_section(self):
        self.assertNotIn("NOVA.md", system_prompt("w", "act"))


class TodoTests(unittest.IsolatedAsyncioTestCase):
    def test_the_agent_is_told_to_use_the_list(self):
        for mode in ("act", "plan"):
            self.assertIn("todo_write", system_prompt("w", mode))

    async def test_todo_write_emits_the_list_in_any_mode_without_asking(self):
        items = [{"text": "Read the code", "status": "done"}, {"text": "Fix it", "status": "in_progress"}]
        h = Harness(reply(call("todo_write", items=items)))
        await h.run(mode="plan")
        self.assertEqual(h.of("agent.todo"), [{"items": items}])
        self.assertEqual((h.asked, h.ops, h.of("agent.step")), ([], [], []))
        self.assertIn("todo_write", TOOL_NAMES)
        self.assertEqual(MessageType.AGENT_TODO.value, "agent.todo")

    async def test_bad_lists_are_refused(self):
        for items in (None, "x", [{"text": "", "status": "done"}], [{"text": "a", "status": "later"}],
                      [{"text": "a" * 201, "status": "done"}], [{"text": "a", "status": "done"}] * 21, [3]):
            with self.subTest(items=str(items)[:40]):
                h = Harness(reply(call("todo_write", items=items)))
                _, history = await h.run()
                self.assertEqual(h.of("agent.todo"), [])
                self.assertIn("bad_arguments", history[-2]["content"])


class AutoAcceptTests(unittest.IsolatedAsyncioTestCase):
    async def test_edit_applies_without_asking_and_shows_the_diff(self):
        h = Harness(reply(call("edit_file", path="a.py", old_text="1", new_text="2")), files={"a.py": "x = 1\n"})
        await h.run(auto_accept=True)
        self.assertEqual(h.asked, [])
        self.assertIn("edit_file", h.ops)
        running = h.of("agent.step")[0]
        self.assertTrue(running["auto"])
        self.assertIn("+x = 2", running["diff"])

    async def test_commands_still_ask(self):
        h = Harness(reply(call("run_command", command="dir")))
        await h.run(auto_accept=True)
        self.assertEqual(h.asked, ["command"])

    async def test_without_the_switch_edits_ask(self):
        h = Harness(reply(call("write_file", path="b.py", content="y")))
        await h.run()
        self.assertEqual(h.asked, ["edit"])

    async def test_plan_mode_ignores_auto_accept(self):
        h = Harness(reply(call("write_file", path="b.py", content="y")))
        await h.run(mode="plan", auto_accept=True)
        self.assertEqual(h.ops, [])


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_nova_md_is_read_and_cut_and_auto_accept_comes_from_the_message(self):
        import asyncio

        from nova.code.protocol import Envelope
        from nova.code.runtime import SessionRuntime
        from nova.code.sessions import SessionHub
        from nova.code.store import MemoryStore

        hub = SessionHub()
        session = hub.create("alice", "demo")
        seen, asked = [], []

        async def llm(messages, tools, on_text=None):
            seen.append(messages[0]["content"])
            if len(seen) == 1:
                return reply(call("write_file", path="b.py", content="y"))
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        runtime = SessionRuntime(hub, llm=llm, store=MemoryStore())

        async def driver(sid, op, args, call_id=None):
            if op == "read_file" and args["path"] == "NOVA.md":
                return {"ok": True, "data": {"content": "R" * 30_000, "sha256": "s"}}
            if op == "read_file":
                return {"ok": False, "error": {"code": "not_found", "message": ""}}
            return {"ok": True, "data": {"sha256": "n"}}

        runtime.call_driver = driver
        events = []
        hub.subscribe(session.id, "ui", events.append)
        hub.has_role = lambda sid, role: True
        runtime.ask_approval = lambda *a: asked.append(a)
        runtime.on_event(session, Envelope(v=1, type="user.message", session_id=session.id,
                                           payload={"text": "hi", "auto_accept": True}), "ui")
        for _ in range(200):
            if any(e.type.value == "run.done" for e in events):
                break
            await asyncio.sleep(0.01)
        self.assertEqual(seen[0].count("R" * 20_480), 1)
        self.assertNotIn("R" * 20_481, seen[0])
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
