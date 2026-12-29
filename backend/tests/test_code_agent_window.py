"""Slice 7d: session titles and working state, the read-only side chat, one folder for many sessions."""

import asyncio
import json
import unittest
from unittest import mock

from nova.code.protocol import Envelope, MessageType
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.code.store import MemoryStore, SessionRecord, TurnRecord


def turn(sid, index, text):
    return TurnRecord(id=f"t{index}", session_id=sid, owner_id="alice", index=index, user_text=text, mode="act")


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub, self.store, self.seen = SessionHub(), MemoryStore(), []
        self.replies = []

        async def llm(messages, tools, on_text=None):
            self.seen.append((messages, [t["function"]["name"] for t in tools]))
            content, calls = self.replies.pop(0) if self.replies else ("answer", [])
            return {"content": content, "tool_calls": calls, "total_tokens": 5}

        self.runtime = SessionRuntime(self.hub, llm=llm, store=self.store)
        self.driven = []

        async def driver(sid, op, args, call_id=None):
            self.driven.append(op)
            return {"ok": True, "data": {"content": "hello"}}

        self.runtime.call_driver = driver
        self.model = mock.patch("nova.code.runtime._model_for", mock.AsyncMock(return_value=None))
        self.model.start()
        self.addCleanup(self.model.stop)

    async def session(self, owner="alice", folder=""):
        s = self.hub.create(owner, "demo", "act", "")
        await self.store.save_session(SessionRecord(id=s.id, owner_id=owner, workspace="demo", mode="act",
                                                    created_at=s.created, last_active=s.created, folder=folder))
        return s


class TitleTests(Base):
    async def test_the_first_message_names_the_session(self):
        s = await self.session()
        await self.store.save_turn(turn(s.id, 0, "/compact"))
        await self.store.save_turn(turn(s.id, 1, "Fix the login\n  page " + "x" * 200))
        await self.store.save_turn(turn(s.id, 2, "something else"))
        title = (await self.store.get_session(s.id, "alice")).title
        self.assertTrue(title.startswith("Fix the login page x"), title)
        self.assertEqual(len(title), 80)


class SideChatTests(Base):
    async def test_it_reads_but_cannot_change_anything(self):
        s = await self.session()
        await self.store.save_turn(turn(s.id, 0, "earlier question"))

        def call(name, args):
            return {"id": name, "name": name, "arguments": args, "raw_arguments": json.dumps(args)}

        self.replies = [("", [call("write_file", {"path": "a", "content": "x"}), call("run_command", {"command": "x"}),
                              call("git_status", {})]), ("It is fine.", [])]
        self.assertTrue(self.hub.try_lock_turn(s.id, "main-turn"), "the main agent is busy")
        answer = await self.runtime.side_chat(s, "what did we do?", [{"role": "user", "text": "hi"}])
        self.assertEqual(answer["answer"], "It is fine.")
        self.assertEqual(self.driven, ["git.status"])
        self.assertNotIn("write_file", self.seen[0][1])
        self.assertIn("earlier question", str(self.seen[0][0]))
        self.assertEqual(len(await self.store.list_turns(s.id)), 1, "nothing is stored")
        self.assertEqual(self.runtime._state(s.id).history, [])

    async def test_the_daily_limit_applies(self):
        from nova.code.runtime import SideRefused
        from nova.settings import settings

        s = await self.session()
        with mock.patch.object(settings, "NOVA_CODE_DAILY_TOKENS", 0), self.assertRaises(SideRefused):
            await self.runtime.side_chat(s, "hi", [])
        self.assertEqual(self.seen, [])


class SharedFolderTests(Base):
    async def test_only_one_agent_runs_in_a_folder(self):
        first = await self.session(folder="f1")
        second = await self.session(folder="f1")
        events = []
        self.hub.subscribe(second.id, "ui", events.append)
        self.assertTrue(self.hub.try_lock_turn(first.id, "busy"))
        self.runtime.on_event(second, Envelope(v=1, type="user.message", session_id=second.id,
                                               payload={"text": "go"}), "ui")
        for _ in range(100):
            if any(e.type == MessageType.ERROR for e in events):
                break
            await asyncio.sleep(0.01)
        self.assertEqual([e.payload["code"] for e in events if e.type == MessageType.ERROR], ["folder_busy"])
        self.assertEqual(self.seen, [])


class AttachTests(Base):
    async def test_attach_asks_the_connected_driver_to_join(self):
        from fastapi import HTTPException

        from nova.api.routes import code as route

        a, b = await self.session(), await self.session()
        other = await self.session(owner="bob")
        got = []
        request = mock.Mock(base_url="http://nova/")
        with mock.patch.object(route, "hub", self.hub), mock.patch.object(route, "get_store", lambda: self.store), \
             mock.patch.object(route.settings, "NOVA_CODE_ENABLED", True):
            body = route.AttachRequest(from_session=a.id)
            with self.assertRaises(HTTPException) as none:
                await route.attach_session(b.id, body, request, {"_id": "alice"})
            self.assertEqual(none.exception.status_code, 409)
            self.hub.subscribe(a.id, "driver", got.append, exclusive=True)
            await route.attach_session(b.id, body, request, {"_id": "alice"})
            with self.assertRaises(HTTPException) as foreign:
                await route.attach_session(other.id, body, request, {"_id": "alice"})
        self.assertEqual(foreign.exception.status_code, 404)
        self.assertEqual(got[-1].type, MessageType.DRIVER_ATTACH)
        self.assertEqual(got[-1].payload["session_id"], b.id)
        self.assertEqual(self.hub.replay(a.id, 0, "driver")[0], [], "the token is never replayed")


class DriverAttachTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_driver_hands_an_attach_to_its_runner(self):
        from nova.code.driver.client import DriverState, serve

        frames = [{"type": "driver.attach", "seq": 1, "payload": {"session_id": "cs_b", "token": "t"}}]

        class Sock:
            async def send(self, message):
                pass

            async def recv(self):
                if not frames:
                    raise ConnectionError
                return json.dumps(frames.pop(0))

        got = []
        with self.assertRaises(ConnectionError):
            await serve(Sock(), "cs_a", mock.Mock(), DriverState(), on_attach=lambda s, t: got.append((s, t)))
        self.assertEqual(got, [("cs_b", "t")])


if __name__ == "__main__":
    unittest.main()
