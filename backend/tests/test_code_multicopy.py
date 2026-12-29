"""Nova Code across backend copies: two (or three) Redis hubs + runtimes sharing one Redis and one store."""

import asyncio
import json
import time
import unittest
from unittest import mock

from nova.code.protocol import Envelope, MessageType
from nova.code.runtime import SessionRuntime
from nova.code.store import MemoryStore
from tests.redis_testing import RedisTestCase

UI_SENDS = {"user.message": "ui", "approval.decision": "ui", "run.cancel": "all"}
DRIVER_SENDS = {"tool.result": "ui", "tool.output": "ui"}


def env(sid, kind, **payload):
    return Envelope(v=1, type=kind, session_id=sid, payload=payload)


def tool_call(name, args, id="c1"):
    return {"id": id, "name": name, "arguments": args, "raw_arguments": json.dumps(args)}


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def __call__(self, messages, tools, on_text=None, **kwargs):
        content, calls = self.replies.pop(0) if self.replies else ("done", [])
        return {"content": content, "tool_calls": calls, "total_tokens": 1}


class Copy:
    """One backend copy: its hub and runtime. send() does what the session route does with a frame."""

    def __init__(self, case, llm=None):
        from nova.code.redis_hub import RedisSessionHub

        self.hub = RedisSessionHub(prefix=case.prefix, url=case.url, presence_ttl=2, heartbeat=0.3, lock_ms=2000)
        case.addCleanup(self.hub.close)
        self.rt = SessionRuntime(self.hub, llm=llm or ScriptedLLM(), store=case.store, tool_timeout=10)

    def join(self, session):
        self.hub.restore(session, [])
        self.session = self.hub.get(session.id, session.owner_id) or session

    def send(self, role, kind, **payload):
        target = (UI_SENDS if role == "ui" else DRIVER_SENDS)[kind]
        stored = self.hub.publish(self.session.id, env(self.session.id, kind, **payload), to=target, origin=role)
        self.rt.on_event(self.session, stored, role)
        return stored


class MultiCopyTests(RedisTestCase):
    async def asyncSetUp(self):
        self.store = MemoryStore()

    def copies(self, *llms):
        made = [Copy(self, llm) for llm in llms]
        session = made[0].hub.create("alice", "demo")
        for c in made:
            c.join(session)
        self.sid = session.id
        return made

    def watch_ui(self, copy):
        seen = []
        self.addCleanup(copy.hub.subscribe(self.sid, "ui", seen.append))
        return seen

    def fake_driver(self, copy, answer=None):
        """A driver connected to `copy`; answer(env) -> data dict answers tool requests automatically."""
        requests = []

        def on_driver(e):
            if e.type != MessageType.TOOL_REQUEST:
                requests.append(e)
                return
            requests.append(e)
            op = str(e.payload.get("op", ""))
            if op.startswith("nova."):
                data = {"text": "", "exists": False}
            elif op == "read_file" and e.payload.get("args", {}).get("path") == "NOVA.md":
                data = {"content": ""}  # read at the start of every turn
            elif "/skills" in str(e.payload.get("args", {}).get("path", "")):
                requests.pop()  # also looked for at the start of every turn; no skill folders here
                data = {"entries": []}
            elif answer is None:
                return
            else:
                data = answer(e)
            call_id = e.payload["call_id"]
            copy.loop.call_soon_threadsafe(lambda: copy.send("driver", "tool.result", call_id=call_id, ok=True,
                                                             data=data))

        copy.loop = asyncio.get_running_loop()
        unsubscribe = copy.hub.subscribe(self.sid, "driver", on_driver, exclusive=True)
        self.addCleanup(unsubscribe)
        return requests, unsubscribe

    async def until(self, check, timeout=5.0, what="condition"):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if check():
                return
            await asyncio.sleep(0.02)
        self.fail(f"{what} not met")

    @staticmethod
    def done(seen):
        return [e.payload for e in seen if e.type == MessageType.RUN_DONE]

    async def test_turn_on_copy_b_with_driver_on_copy_a_completes_tool_call(self):
        a, b = self.copies(None, ScriptedLLM(("", [tool_call("read_file", {"path": "a.py"})]), ("read it", [])))
        requests, _ = self.fake_driver(a, answer=lambda e: {"content": "x = 1"})
        seen = self.watch_ui(b)
        await asyncio.sleep(0.2)
        b.send("ui", "user.message", text="read a.py")
        await self.until(lambda: self.done(seen), what="run.done")
        self.assertEqual(self.done(seen)[-1]["reason"], "completed")
        ops = [r.payload["op"] for r in requests if r.type == MessageType.TOOL_REQUEST]
        self.assertIn("read_file", ops)

    async def test_approval_from_page_on_other_copy_unblocks_turn(self):
        a, b = self.copies(None, ScriptedLLM(("", [tool_call("write_file", {"path": "n.txt", "content": "hi"})]),
                                             ("written", [])))
        self.fake_driver(a, answer=lambda e: {"sha256": "0" * 64, "created": True})
        seen = self.watch_ui(a)
        await asyncio.sleep(0.2)
        b.send("ui", "user.message", text="write n.txt")
        await self.until(lambda: any(e.type == MessageType.APPROVAL_REQUEST for e in seen), what="approval.request")
        approval = next(e for e in seen if e.type == MessageType.APPROVAL_REQUEST)
        a.send("ui", "approval.decision", approval_id=approval.payload["approval_id"], approved=True)
        await self.until(lambda: self.done(seen), what="run.done")
        self.assertEqual(self.done(seen)[-1]["reason"], "completed")

    async def test_stop_from_other_copy_ends_turn_within_one_second(self):
        a, b = self.copies(None, ScriptedLLM(("", [tool_call("run_command", {"command": "sleep 30"})])))
        requests, _ = self.fake_driver(a)  # never answers the command: it "runs"
        seen = self.watch_ui(a)
        await asyncio.sleep(0.2)
        b.send("ui", "user.message", text="run it")
        await self.until(lambda: any(e.type == MessageType.APPROVAL_REQUEST for e in seen), what="approval.request")
        approval = next(e for e in seen if e.type == MessageType.APPROVAL_REQUEST)
        a.send("ui", "approval.decision", approval_id=approval.payload["approval_id"], approved=True)
        await self.until(lambda: any(r.type == MessageType.TOOL_REQUEST and r.payload["op"] == "run_command"
                                     for r in requests), what="command request")
        started = time.monotonic()
        a.send("ui", "run.cancel")
        await self.until(lambda: any(e.type == MessageType.SESSION_STATE and e.payload.get("running") is False
                                     for e in seen), timeout=2, what="stopped")
        self.assertLessEqual(time.monotonic() - started, 1.0)
        self.assertEqual(self.done(seen)[-1]["reason"], "cancelled")
        await self.until(lambda: any(r.type == MessageType.RUN_CANCEL for r in requests), what="driver got Stop")

    async def test_tool_request_executed_once(self):
        a, b, c = self.copies(None, ScriptedLLM(("", [tool_call("read_file", {"path": "a.py"})]), ("ok", [])), None)
        requests, _ = self.fake_driver(a, answer=lambda e: {"content": ""})
        seen = self.watch_ui(c)
        await asyncio.sleep(0.2)
        b.send("ui", "user.message", text="go")
        await self.until(lambda: self.done(seen), what="run.done")
        await asyncio.sleep(0.3)
        ids = [r.payload["call_id"] for r in requests if r.type == MessageType.TOOL_REQUEST]
        self.assertEqual(len(ids), len(set(ids)))

    async def test_two_copies_start_one_turn(self):
        gate = asyncio.Event()

        async def slow(messages, tools, on_text=None, **kwargs):
            await gate.wait()
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        a, b = self.copies(slow, slow)
        seen = self.watch_ui(a)
        await asyncio.sleep(0.2)
        a.send("ui", "user.message", text="one")
        b.send("ui", "user.message", text="two")
        await self.until(lambda: any(e.type == MessageType.ERROR for e in seen), what="refusal")
        refusal = next(e for e in seen if e.type == MessageType.ERROR)
        self.assertEqual(refusal.payload["code"], "run_in_progress")
        self.assertTrue(a.rt.is_running(self.sid) and b.rt.is_running(self.sid))
        gate.set()
        await self.until(lambda: len(self.done(seen)) == 1, what="one run.done")
        await asyncio.sleep(0.3)
        self.assertEqual(len(self.done(seen)), 1)

    async def test_driver_leaving_another_copy_fails_pending_call_promptly(self):
        a, b = self.copies(None, ScriptedLLM(("", [tool_call("read_file", {"path": "a.py"})]), ("gave up", [])))
        requests, unsubscribe = self.fake_driver(a)  # holds the request without answering
        seen = self.watch_ui(b)
        await asyncio.sleep(0.2)
        b.send("ui", "user.message", text="read")
        await self.until(lambda: any(r.type == MessageType.TOOL_REQUEST and r.payload["op"] == "read_file"
                             and r.payload["args"]["path"] == "a.py"
                                     for r in requests), what="request")
        unsubscribe()
        a.hub.publish(self.sid, env(self.sid, "session.state", driver_connected=False), to="ui")  # as the route does
        started = time.monotonic()
        await self.until(lambda: self.done(seen), timeout=3, what="run.done")
        self.assertLess(time.monotonic() - started, 3)
        failed = [e for e in seen if e.type == MessageType.AGENT_STEP and e.payload.get("status") == "failed"]
        self.assertEqual(failed[-1].payload["error"]["code"], "driver_disconnected")

    async def test_history_reloaded_when_last_turn_ran_elsewhere(self):
        b_llm_calls = []

        async def b_llm(messages, tools, on_text=None, **kwargs):
            b_llm_calls.append([m.get("content") for m in messages if m["role"] == "user"])
            return {"content": "second answer", "tool_calls": [], "total_tokens": 1}

        a, b = self.copies(ScriptedLLM(("first answer", [])), b_llm)
        seen = self.watch_ui(a)
        await asyncio.sleep(0.2)
        a.send("ui", "user.message", text="first question")
        await self.until(lambda: len(self.done(seen)) == 1 and self.store.turns, what="first turn stored")
        await self.until(lambda: not a.hub.turn_locked(self.sid), what="lock released")
        b.send("ui", "user.message", text="second question")
        await self.until(lambda: len(self.done(seen)) == 2, what="second run.done")
        self.assertEqual(b_llm_calls[0], ["first question", "second question"])

    async def test_lost_turn_is_reported_to_page(self):
        a, b = self.copies(None, None)
        seen = self.watch_ui(a)
        self.assertTrue(b.hub.try_lock_turn(self.sid, "t1"))  # a turn running on b...
        self.assertFalse(a.rt.check_lost_turn(self.sid, last_running=True))
        b.hub.close(abandon=True)  # ...and b dies: its lock expires (lock_ms=2000)
        await self.until(lambda: not a.hub.turn_locked(self.sid), timeout=4, what="lock expired")
        self.assertTrue(a.rt.check_lost_turn(self.sid, last_running=True))
        await self.until(lambda: any(e.type == MessageType.ERROR for e in seen), what="error")
        err = next(e for e in seen if e.type == MessageType.ERROR)
        self.assertEqual(err.payload["message"], "The server running this turn restarted. Send your message again.")
        self.assertTrue(any(e.type == MessageType.SESSION_STATE and e.payload.get("running") is False for e in seen))
        self.assertFalse(a.rt.check_lost_turn(self.sid, last_running=False))


class TurnStartFailureTests(MultiCopyTests.__base__):
    async def asyncSetUp(self):
        self.store = MemoryStore()

    async def test_turn_lock_is_released_when_the_turn_cannot_start(self):
        import redis

        a, b = MultiCopyTests.copies(self, ScriptedLLM(), ScriptedLLM())
        with mock.patch.object(a.hub, "watch", side_effect=redis.ConnectionError("down")):
            with self.assertRaises(redis.ConnectionError):
                a.send("ui", "user.message", text="hi")
        self.assertTrue(b.hub.try_lock_turn(self.sid, "next"))  # not held until the pod restarts
        b.hub.unlock_turn(self.sid, "next")


class RedisDownTests(unittest.TestCase):
    def test_redis_down_returns_503_and_health_reports_down(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from nova.api.routes import code as code_routes
        from nova.auth.dependencies import get_current_user
        from nova.settings import settings

        from nova.api.middleware.errors import register_safe_error_handlers

        app = FastAPI()
        register_safe_error_handlers(app)  # as in main.py: it replaces 5xx details unless allow-listed
        app.include_router(code_routes.router)
        app.dependency_overrides[get_current_user] = lambda: {"_id": "alice"}
        client = TestClient(app)
        with mock.patch.object(settings, "NOVA_CODE_ENABLED", True), \
                mock.patch.object(settings, "REDIS_URL", "redis://127.0.0.1:1/0"), \
                mock.patch.object(code_routes, "redis_available", return_value=False):
            listed = client.get("/api/code/sessions")
            self.assertEqual(listed.status_code, 503)
            self.assertEqual(listed.json()["detail"]["code"], "live_unavailable")
            self.assertEqual(listed.json()["detail"]["message"], "Live sessions are unavailable right now.")
            self.assertEqual(client.get("/api/code/health").json(), {"redis": "down"})
        with mock.patch.object(settings, "NOVA_CODE_ENABLED", True), mock.patch.object(settings, "REDIS_URL", ""):
            self.assertEqual(client.get("/api/code/health").json(), {"redis": "off"})


if __name__ == "__main__":
    unittest.main()
