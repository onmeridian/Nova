"""Findings of the slice 7d review."""

import asyncio
import pathlib
import unittest

from nova.code.protocol import Envelope, MessageType
from nova.code.sessions import SessionHub, SessionLimitReached
from tests.test_code_agent_window import Base


class SessionCapTests(unittest.TestCase):
    def test_sessions_only_a_driver_holds_do_not_use_up_the_cap(self):
        hub = SessionHub(max_per_owner=2)
        for _ in range(2):
            s = hub.create("alice", "demo")
            hub.subscribe(s.id, "driver", lambda e: None)
        hub.create("alice", "demo")
        hub.create("alice", "demo")
        with self.assertRaises(SessionLimitReached):
            hub.create("alice", "demo")


class FolderTests(Base):
    async def test_the_driver_says_which_folder_it_has(self):
        s = await self.session(folder="old")
        await self.store.set_folder(s.id, "alice", "abc123")
        self.assertEqual((await self.store.get_session(s.id, "alice")).folder, "abc123")
        await self.store.set_folder(s.id, "bob", "x")
        self.assertEqual((await self.store.get_session(s.id, "alice")).folder, "abc123")
        client = pathlib.Path("nova/code/driver/client.py").read_text(encoding="utf-8")
        self.assertIn('hello["folder"]', client)
        route = pathlib.Path("nova/api/routes/code.py").read_text(encoding="utf-8")
        self.assertIn("set_folder(", route)

    async def test_rewind_waits_for_the_other_agent_in_the_folder(self):
        first = await self.session(folder="f1")
        second = await self.session(folder="f1")
        events = []
        self.hub.subscribe(second.id, "ui", events.append)
        self.assertTrue(self.hub.try_lock_turn(first.id, "busy"))
        self.runtime.on_event(second, Envelope(v=1, type="code.rewind", session_id=second.id,
                                               payload={"turn_id": "t0"}), "ui")
        for _ in range(100):
            if any(e.type == MessageType.CODE_REWOUND for e in events):
                break
            await asyncio.sleep(0.01)
        done = [e for e in events if e.type == MessageType.CODE_REWOUND][-1]
        self.assertIn("working in this folder", done.payload["error"])
        self.assertEqual(self.driven, [])


class SideOnAnotherCopyTests(Base):
    async def test_the_side_chat_listens_for_answers_from_other_copies(self):
        s = await self.session()
        watched = []
        self.hub.watch = lambda sid: watched.append("on") or (lambda: watched.append("off"))

        async def llm(messages, tools, on_text=None):
            self.assertEqual(watched, ["on"])
            self.assertTrue(self.runtime.hears_other_copies(s.id))
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        self.runtime.llm = llm
        await self.runtime.side_chat(s, "q", [])
        self.assertEqual(watched, ["on", "off"])
        self.assertFalse(self.runtime.hears_other_copies(s.id))


if __name__ == "__main__":
    unittest.main()
