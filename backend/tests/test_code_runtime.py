import json
import asyncio
import unittest

from nova.code.protocol import Envelope
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.llm.tool_calling import ToolCallingUnavailable


def env(sid, kind, **payload):
    return Envelope(v=1, type=kind, session_id=sid, payload=payload)


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def __call__(self, messages, tools, on_text=None):
        content, calls = self.replies.pop(0) if self.replies else ("done", [])
        return {"content": content, "tool_calls": calls, "total_tokens": 1}


def tool_call(name, args, id="c1"):
    import json
    return {"id": id, "name": name, "arguments": args, "raw_arguments": json.dumps(args)}


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = SessionHub()
        self.session = self.hub.create("alice", "demo")
        self.sid = self.session.id
        self.ui, self.driver = [], []
        self.hub.subscribe(self.sid, "ui", self.ui.append)

    def runtime(self, *replies, llm=None, **kw):
        self.rt = SessionRuntime(self.hub, llm=llm or ScriptedLLM(*replies), **kw)
        return self.rt

    def connect_driver(self):
        def on_driver(e):
            # The .nova reads and notes every turn makes are answered here (an empty scratchbook);
            # the tests drive every other request by hand.
            if e.type == MessageType.TOOL_REQUEST and str(e.payload.get("op", "")).startswith("nova."):
                self.rt.on_event(self.session, env(self.sid, "tool.result", call_id=e.payload["call_id"], ok=True,
                                                   data={"text": "", "exists": False}), "driver")
                return
            if e.type == MessageType.TOOL_REQUEST and e.payload.get("args") == {"path": "NOVA.md"}:  # no instructions file
                self.rt.on_event(self.session, env(self.sid, "tool.result", call_id=e.payload["call_id"], ok=False,
                                                   error={"code": "not_found", "message": "missing"}), "driver")
                return
            if e.type == MessageType.TOOL_REQUEST and "/skills" in str(e.payload.get("args")):  # no skill folders
                self.rt.on_event(self.session, env(self.sid, "tool.result", call_id=e.payload["call_id"], ok=False,
                                                   error={"code": "not_a_folder", "message": "missing"}), "driver")
                return
            self.driver.append(e)
        return self.hub.subscribe(self.sid, "driver", on_driver)

    async def until(self, predicate, timeout=2.0):
        for _ in range(int(timeout / 0.01)):
            if predicate():
                return
            await asyncio.sleep(0.01)
        self.fail("condition not met; ui saw " + str([e.type.value for e in self.ui]))

    def ui_types(self):
        return [e.type.value for e in self.ui]

    def done_reason(self):
        done = [e for e in self.ui if e.type.value == "run.done"]
        return done[-1].payload["reason"] if done else None

    def send(self, rt, kind, role="ui", **payload):
        rt.on_event(self.session, env(self.sid, kind, **payload), role)

    async def test_message_runs_the_agent_and_finishes(self):
        rt = self.runtime(("Hi!", []))
        self.send(rt, "user.message", text="hello")
        await self.until(lambda: self.done_reason() == "completed")
        delta = next(e for e in self.ui if e.type.value == "agent.delta")
        self.assertEqual(delta.payload["text"], "Hi!")

    async def test_second_message_while_running_is_refused(self):
        gate = asyncio.Event()

        async def slow(messages, tools, on_text=None):
            await gate.wait()
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        rt = self.runtime(llm=slow)
        self.send(rt, "user.message", text="one")
        await asyncio.sleep(0)
        self.send(rt, "user.message", text="two")
        await self.until(lambda: any(e.type.value == "error" for e in self.ui))
        err = next(e for e in self.ui if e.type.value == "error")
        self.assertEqual(err.payload["code"], "run_in_progress")
        gate.set()
        await self.until(lambda: self.done_reason() == "completed")

    async def test_tool_call_round_trips_through_the_driver(self):
        self.connect_driver()
        rt = self.runtime(("", [tool_call("read_file", {"path": "a.py"})]), ("read it", []))
        self.send(rt, "user.message", text="read a.py")
        await self.until(lambda: any(e.type.value == "tool.request" for e in self.driver))
        req = next(e for e in self.driver if e.type.value == "tool.request")
        self.assertEqual((req.payload["op"], req.payload["args"]), ("read_file", {"path": "a.py"}))
        self.send(rt, "tool.result", role="driver", call_id=req.payload["call_id"], ok=True, data={"content": "x"})
        await self.until(lambda: self.done_reason() == "completed")

    async def test_without_a_driver_tools_fail_cleanly(self):
        rt = self.runtime(("", [tool_call("list_dir", {})]), ("no folder", []))
        self.send(rt, "user.message", text="look")
        await self.until(lambda: self.done_reason() == "completed")
        failed = [e for e in self.ui if e.type.value == "agent.step" and e.payload["status"] == "failed"]
        self.assertEqual(failed[0].payload["error"]["code"], "workspace_driver_unavailable")

    async def test_driver_leaving_fails_the_pending_call(self):
        leave = self.connect_driver()
        rt = self.runtime(("", [tool_call("list_dir", {})]), ("lost it", []))
        self.send(rt, "user.message", text="look")
        await self.until(lambda: any(e.type.value == "tool.request" for e in self.driver))
        leave()
        rt.driver_left(self.sid)
        await self.until(lambda: self.done_reason() == "completed")
        failed = [e for e in self.ui if e.type.value == "agent.step" and e.payload["status"] == "failed"]
        self.assertEqual(failed[0].payload["error"]["code"], "driver_disconnected")

    async def test_approval_decision_lets_the_command_run(self):
        self.connect_driver()
        rt = self.runtime(("", [tool_call("run_command", {"command": "pytest"})]), ("ran", []))
        self.send(rt, "user.message", text="test it")
        await self.until(lambda: "approval.request" in self.ui_types())
        req = next(e for e in self.ui if e.type.value == "approval.request")
        self.assertEqual((req.payload["kind"], req.payload["command"]), ("command", "pytest"))
        self.send(rt, "approval.decision", approval_id=req.payload["approval_id"], approved=True)
        await self.until(lambda: any(e.type.value == "tool.request" for e in self.driver))
        call = next(e for e in self.driver if e.type.value == "tool.request")
        self.send(rt, "tool.result", role="driver", call_id=call.payload["call_id"], ok=True, data={"exit_code": 0})
        await self.until(lambda: self.done_reason() == "completed")

    async def test_stop_during_approval_cancels_the_run(self):
        rt = self.runtime(("", [tool_call("run_command", {"command": "pytest"})]))
        self.send(rt, "user.message", text="test it")
        await self.until(lambda: "approval.request" in self.ui_types())
        self.send(rt, "run.cancel")
        await self.until(lambda: self.done_reason() == "cancelled")
        self.send(rt, "user.message", text="again")  # a new run can start afterwards
        await self.until(lambda: self.ui_types().count("run.done") == 2)

    async def test_provider_problem_ends_with_a_clear_error(self):
        async def unavailable(messages, tools, on_text=None):
            raise ToolCallingUnavailable("Nova Code's agent needs LLM_PROVIDER=azure_openai")

        rt = self.runtime(llm=unavailable)
        self.send(rt, "user.message", text="hello")
        await self.until(lambda: self.done_reason() == "error")
        done = next(e for e in self.ui if e.type.value == "run.done")
        self.assertIn("azure_openai", done.payload["message"])

    async def test_empty_or_huge_messages_are_refused(self):
        rt = self.runtime(("x", []))
        self.send(rt, "user.message", text="   ")
        self.send(rt, "user.message", text="x" * 20_001)
        await self.until(lambda: self.ui_types().count("error") == 2)
        self.assertEqual({e.payload["code"] for e in self.ui if e.type.value == "error"}, {"bad_message"})


    async def test_driver_requests_use_the_agent_call_id(self):
        self.connect_driver()
        rt = self.runtime(("", [tool_call("list_dir", {}, id="call_7")]), ("ok", []))
        self.send(rt, "user.message", text="look")
        await self.until(lambda: any(e.type.value == "tool.request" for e in self.driver))
        req = next(e for e in self.driver if e.type.value == "tool.request")
        self.assertEqual(req.payload["call_id"], "call_7")
        self.send(rt, "tool.result", role="driver", call_id="call_7", ok=True, data={})
        await self.until(lambda: self.done_reason() == "completed")


    # ---------- review fixes ----------
    async def test_a_message_after_stop_still_works(self):
        seen = []

        async def strict(messages, tools, on_text=None):
            # Like Azure: every assistant tool call needs a tool reply before the next request.
            open_ids = set()
            for m in messages:
                open_ids |= {c["id"] for c in m.get("tool_calls") or []}
                if m.get("role") == "tool":
                    open_ids.discard(m["tool_call_id"])
            if open_ids:
                raise RuntimeError("Azure OpenAI request failed (400)")
            seen.append(len(messages))
            if len(seen) == 1:
                return {"content": "", "tool_calls": [tool_call("run_command", {"command": "pytest"})], "total_tokens": 1}
            return {"content": "fine", "tool_calls": [], "total_tokens": 1}

        rt = self.runtime(llm=strict)
        self.send(rt, "user.message", text="test it")
        await self.until(lambda: "approval.request" in self.ui_types())
        self.send(rt, "run.cancel")
        await self.until(lambda: self.done_reason() == "cancelled")
        self.send(rt, "user.message", text="never mind, say fine")
        await self.until(lambda: self.ui_types().count("run.done") == 2)
        self.assertEqual(self.done_reason(), "completed")

    async def test_running_state_is_published_and_queryable(self):
        rt = self.runtime(("hi", []))
        self.assertFalse(rt.is_running(self.sid))
        self.send(rt, "user.message", text="hello")
        await self.until(lambda: self.done_reason() == "completed")
        states = [e.payload.get("running") for e in self.ui if e.type.value == "session.state"]
        self.assertEqual(states, [True, False])
        self.assertFalse(rt.is_running(self.sid))

    async def test_swept_sessions_are_forgotten_and_publishing_to_them_is_safe(self):
        from datetime import datetime, timedelta, timezone
        rt = self.runtime(("hi", []))
        self.send(rt, "user.message", text="hello")
        await self.until(lambda: self.done_reason() == "completed")
        self.hub._sessions[self.sid].subscribers["ui"].clear()
        self.assertEqual(self.hub.sweep(now=datetime.now(timezone.utc) + timedelta(hours=2)), 1)
        self.assertNotIn(self.sid, rt._runs)
        rt._publish(self.sid, "agent.delta", {"text": "late"})  # must not raise


if __name__ == "__main__":
    unittest.main()


import shutil  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

from nova.code.driver.workspace import Workspace, WorkspaceError  # noqa: E402
from nova.code.protocol import MessageType  # noqa: E402
from nova.code.store import MemoryStore  # noqa: E402


class GatedLLM:
    """Replies from a script that each test extends per turn; a reply "WAIT" blocks on gate."""

    def __init__(self):
        self.script = []
        self.gate = asyncio.Event()

    async def __call__(self, messages, tools, on_text=None):
        reply = self.script.pop(0) if self.script else ("done", [])
        if reply == "WAIT":
            await self.gate.wait()
            reply = ("done", [])
        content, calls = reply
        return {"content": content, "tool_calls": calls, "total_tokens": 3}


class DriverHarness(unittest.IsolatedAsyncioTestCase):
    """A runtime whose driver is a real Workspace in a temp folder."""

    async def asyncSetUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "a.py").write_bytes(b"one\n")
        self.ws = Workspace(self.root)
        self.hub = SessionHub()
        self.session = self.hub.create("alice", "demo")
        self.sid = self.session.id
        self.store = MemoryStore()
        self.llm = GatedLLM()
        self.rt = SessionRuntime(self.hub, llm=self.llm, store=self.store)
        self.ui, self.ops = [], []
        self.hub.subscribe(self.sid, "ui", self.on_ui)
        self.unplug = self.hub.subscribe(self.sid, "driver", self.on_driver)
        self.n = 0

    def on_ui(self, e):
        self.ui.append(e)
        if e.type == MessageType.APPROVAL_REQUEST:
            self.send("approval.decision", approval_id=e.payload["approval_id"], approved=True)

    def on_driver(self, e):
        if e.type != MessageType.TOOL_REQUEST:
            return
        p = e.payload
        if "skills" not in str(p["args"].get("path", "")):  # every turn looks for skills; not what tests count
            self.ops.append((p["op"], p["args"]))
        try:
            reply = {"ok": True, "data": self.ws.execute(p["op"], p["args"])}
        except WorkspaceError as err:
            reply = {"ok": False, "error": {"code": err.code, "message": err.message}}
        self.rt.on_event(self.session, env(self.sid, "tool.result", call_id=p["call_id"], **reply), "driver")

    def send(self, kind, **payload):
        e = Envelope(v=1, type=kind, session_id=self.sid, id=f"{kind}-{len(self.ui)}-{self.n}", payload=payload)
        self.n += 1
        self.rt.on_event(self.session, e, "ui")
        return e

    async def until(self, predicate, timeout=3.0):
        for _ in range(int(timeout / 0.01)):
            if predicate():
                return
            await asyncio.sleep(0.01)
        self.fail("condition not met; ui saw " + str([e.type.value for e in self.ui]))

    def of(self, kind):
        return [e for e in self.ui if e.type.value == kind]

    async def turn(self, text, *replies):
        self.llm.script.extend(replies)
        before = len(self.of("turn.stored"))
        self.send("user.message", text=text)
        await self.until(lambda: len(self.of("turn.stored")) > before)
        return self.of("turn.stored")[-1].payload

    def write(self, content, path="a.py", id="w1"):
        return ("", [tool_call("write_file", {"path": path, "content": content}, id=id)])

    async def rewind(self, turn_id, include_changed=()):
        before = len(self.of("code.rewound"))
        self.send("code.rewind", turn_id=turn_id, include_changed=list(include_changed))
        await self.until(lambda: len(self.of("code.rewound")) > before)
        return self.of("code.rewound")[-1].payload


class CheckpointRuntimeTests(DriverHarness):
    async def test_first_write_creates_one_checkpoint_per_turn(self):
        stored = await self.turn("two files", self.write("two\n"), self.write("new\n", "b.py", "w2"), ("ok", []))
        saves = [args for op, args in self.ops if op == "checkpoint.save"]
        self.assertEqual([a["path"] for a in saves], ["a.py", "b.py"])
        self.assertEqual(len({a["checkpoint_id"] for a in saves}), 1)
        self.assertEqual(len([op for op, _ in self.ops if op == "checkpoint.note_after"]), 2)
        self.assertTrue(stored["has_checkpoint"])
        folders = [p.name for p in (self.root / ".nova/checkpoints").iterdir() if p.is_dir()]
        self.assertEqual(folders, [saves[0]["checkpoint_id"]])

    async def test_turn_is_stored_with_events_and_messages(self):
        stored = await self.turn("change it", self.write("two\n"), ("Changed.", []))
        turns = await self.store.list_turns(self.sid)
        self.assertEqual(len(turns), 1)
        t = turns[0]
        self.assertEqual((t.index, t.user_text, t.stop_reason, t.mode), (0, "change it", "completed", "act"))
        self.assertEqual(stored, {"turn_id": t.id, "index": 0, "has_checkpoint": True, "stop_reason": "completed",
                                  "tokens": t.tokens})
        self.assertEqual(t.messages[0], {"role": "user", "content": "change it"})
        self.assertEqual(t.messages[-1], {"role": "assistant", "content": "Changed."})
        kinds = [e["type"] for e in t.events]
        self.assertEqual(kinds[0], "user.message")
        for kind in ("approval.request", "approval.decision", "agent.step", "agent.delta", "run.done"):
            self.assertIn(kind, kinds)
        self.assertNotIn("session.state", kinds)
        self.assertGreater(t.tokens, 0)
        await self.turn("again", ("Sure.", []))
        self.assertEqual([x.index for x in await self.store.list_turns(self.sid)], [0, 1])

    async def test_interrupted_record_exists_while_running(self):
        self.llm.script.extend([self.write("two\n"), "WAIT"])
        self.send("user.message", text="slow")
        await self.until(lambda: any(op == "checkpoint.note_after" for op, _ in self.ops))
        await asyncio.sleep(0.05)
        turns = await self.store.list_turns(self.sid)
        self.assertEqual([(t.stop_reason, bool(t.checkpoint_id)) for t in turns], [("interrupted", True)])
        self.llm.gate.set()
        await self.until(lambda: self.of("turn.stored"))
        self.assertEqual((await self.store.list_turns(self.sid))[0].stop_reason, "completed")

    async def test_plan_lists_the_files(self):
        stored = await self.turn("one", self.write("two\n"), self.write("b\n", "b.py", "w2"), ("ok", []))
        self.send("code.rewind.plan", turn_id=stored["turn_id"])
        await self.until(lambda: self.of("code.rewind.plan.result"))
        plan = self.of("code.rewind.plan.result")[0].payload
        self.assertEqual(plan, {"turn_id": stored["turn_id"], "restore": ["a.py"], "delete": ["b.py"],
                                "changed_since": [], "has_files": True})

    async def test_rewind_restores_then_deletes_turns(self):
        t0 = await self.turn("turn zero", self.write("t0\n"), ("ok", []))
        t1 = await self.turn("turn one", self.write("t1\n"), ("ok", []))
        t2 = await self.turn("turn two", self.write("t2\n"), ("ok", []))
        epoch = self.hub.epoch(self.sid)
        ids = {t["turn_id"]: t for t in (t0, t1, t2)}
        cks = {t.id: t.checkpoint_id for t in await self.store.list_turns(self.sid)}
        done = await self.rewind(t1["turn_id"])
        self.assertEqual((self.root / "a.py").read_bytes(), b"t0\n")
        self.assertEqual(done["failed"], [])
        self.assertEqual(done["restored"], ["a.py"])
        self.assertEqual(done["user_text"], "turn one")
        self.assertEqual([t.id for t in await self.store.list_turns(self.sid)], [t0["turn_id"]])
        history = self.rt._state(self.sid).history
        self.assertEqual(history[0], {"role": "user", "content": "turn zero"})
        self.assertNotIn({"role": "user", "content": "turn one"}, history)
        dropped = [args for op, args in self.ops if op == "checkpoint.drop"]
        self.assertEqual(sorted(dropped[0]["checkpoint_ids"]), sorted([cks[t1["turn_id"]], cks[t2["turn_id"]]]))
        self.assertTrue((self.root / ".nova/checkpoints" / cks[t0["turn_id"]]).is_dir())
        self.assertNotEqual(self.hub.epoch(self.sid), epoch)
        replayed, _ = self.hub.replay(self.sid, 0, "ui")
        self.assertNotIn(t1["turn_id"], {e.turn_id for e in replayed})
        self.assertIn(t0["turn_id"], {e.turn_id for e in replayed})
        self.assertNotIn("code.rewound", [e.type.value for e in replayed])
        nxt = await self.turn("after rewind", ("ok", []))
        self.assertEqual(nxt["index"], 1)
        self.assertTrue(ids)

    async def test_failed_restore_keeps_turns_and_checkpoints(self):
        t0 = await self.turn("zero", self.write("t0\n"), ("ok", []))
        await self.turn("one", self.write("t1\n"), self.write("b\n", "b.py", "w2"), ("ok", []))
        history = list(self.rt._state(self.sid).history)
        real = Path.write_bytes

        def locked(path, data):
            if path.name == "a.py":
                raise PermissionError("locked by another program")
            return real(path, data)

        with mock.patch.object(Path, "write_bytes", locked):
            done = await self.rewind(t0["turn_id"])
        self.assertEqual([f["path"] for f in done["failed"]], ["a.py"])
        self.assertEqual(len(await self.store.list_turns(self.sid)), 2)
        self.assertEqual(self.rt._state(self.sid).history, history)
        self.assertFalse([op for op, _ in self.ops if op == "checkpoint.drop"])
        self.assertEqual(len([p for p in (self.root / ".nova/checkpoints").iterdir() if p.is_dir()]), 2)
        retry = await self.rewind(t0["turn_id"])  # the user closes the program and tries again
        self.assertEqual(retry["failed"], [])
        self.assertEqual((self.root / "a.py").read_bytes(), b"one\n")
        self.assertFalse((self.root / "b.py").exists())

    async def test_rewind_refused_while_running(self):
        t0 = await self.turn("zero", ("ok", []))
        self.llm.script.append("WAIT")
        self.send("user.message", text="slow")
        await self.until(lambda: self.rt.is_running(self.sid))
        done = await self.rewind(t0["turn_id"])
        self.assertEqual(done["error"], "Stop the agent first")
        self.llm.gate.set()
        await self.until(lambda: not self.rt.is_running(self.sid))
        self.assertEqual(len(await self.store.list_turns(self.sid)), 2)

    async def test_rewind_without_driver_only_when_no_checkpoints(self):
        t0 = await self.turn("zero", self.write("t0\n"), ("ok", []))
        t1 = await self.turn("one", ("just talk", []))
        self.unplug()
        refused = await self.rewind(t0["turn_id"])
        self.assertEqual(refused["error"], "Connect the folder to rewind its files")
        self.assertEqual(len(await self.store.list_turns(self.sid)), 2)
        done = await self.rewind(t1["turn_id"])
        self.assertEqual((done["failed"], done["user_text"]), ([], "one"))
        self.assertEqual(len(await self.store.list_turns(self.sid)), 1)

    async def test_changed_files_are_skipped_unless_ticked(self):
        t0 = await self.turn("zero", self.write("t0\n"), ("ok", []))
        (self.root / "a.py").write_bytes(b"mine\n")
        self.send("code.rewind.plan", turn_id=t0["turn_id"])
        await self.until(lambda: self.of("code.rewind.plan.result"))
        self.assertEqual(self.of("code.rewind.plan.result")[0].payload["changed_since"], ["a.py"])
        done = await self.rewind(t0["turn_id"])
        self.assertEqual(done["skipped"], ["a.py"])
        self.assertEqual((self.root / "a.py").read_bytes(), b"mine\n")


class SliceFourFixTests(CheckpointRuntimeTests):
    async def test_turn_stored_is_replayed_after_a_reload(self):
        stored = await self.turn("zero", ("ok", []))
        replayed, _ = self.hub.replay(self.sid, 0, "ui")
        self.assertIn(("turn.stored", stored["turn_id"]), [(e.type.value, e.payload.get("turn_id")) for e in replayed])

    async def test_cancelled_rewind_still_answers(self):
        t0 = await self.turn("zero", self.write("t0\n"), ("ok", []))
        gate = asyncio.Event()
        real = self.rt.call_driver

        async def slow(sid, op, args, call_id=None):
            if op == "checkpoint.restore":
                await gate.wait()
            return await real(sid, op, args, call_id)

        self.rt.call_driver = slow
        self.send("code.rewind", turn_id=t0["turn_id"], include_changed=[])
        await asyncio.sleep(0.05)
        self.send("run.cancel")
        await self.until(lambda: self.of("code.rewound"))
        self.assertTrue(self.of("code.rewound")[-1].payload["error"])
        self.assertEqual(len(await self.store.list_turns(self.sid)), 1)

    async def test_missing_undo_copies_keep_the_turns(self):
        t0 = await self.turn("zero", self.write("t0\n"), ("ok", []))
        shutil.rmtree(self.root / ".nova")
        self.send("code.rewind.plan", turn_id=t0["turn_id"])
        await self.until(lambda: self.of("code.rewind.plan.result"))
        self.assertIn("undo copies", self.of("code.rewind.plan.result")[-1].payload["error"])
        done = await self.rewind(t0["turn_id"])
        self.assertIn("undo copies", done["error"])
        self.assertEqual(len(await self.store.list_turns(self.sid)), 1)



class CommitMessageTests(DriverHarness):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        import os
        import subprocess
        from unittest import mock

        from nova.code.driver.git_ops import REPO_LOCATION_VARS
        patcher = mock.patch.dict(os.environ)  # under a git hook GIT_DIR points at the real repository
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in REPO_LOCATION_VARS:
            os.environ.pop(key, None)
        for args in (["init", "-q", "-b", "main"], ["config", "user.name", "T"], ["config", "user.email", "t@x.io"],
                     ["add", "-A"], ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        self.seen = []
        self.reply = "```\nFix a\n```"

        async def llm(messages, tools, on_text=None):
            self.seen.append((messages, tools))
            if isinstance(self.reply, Exception):
                raise self.reply
            return {"content": self.reply, "tool_calls": [], "total_tokens": 3}

        self.rt.llm = llm

    async def suggest(self):
        self.send("code.commit.suggest")
        await self.until(lambda: self.of("code.commit.suggestion"))
        return self.of("code.commit.suggestion")[-1].payload

    def stage_change(self):
        (self.root / "a.py").write_bytes(b"two\n")
        self.ws.execute("git.stage", {"paths": ["a.py"]})

    async def test_suggest_uses_staged_diff(self):
        self.stage_change()
        self.assertEqual(await self.suggest(), {"text": "Fix a"})
        messages, tools = self.seen[0]
        self.assertEqual(tools, [])
        self.assertIn("+two", messages[-1]["content"])
        replayed, _ = self.hub.replay(self.sid, 0, "ui")
        self.assertNotIn("code.commit.suggestion", [e.type.value for e in replayed])

    async def test_suggest_trims_subject_to_72(self):
        self.stage_change()
        self.reply = "x" * 100 + "\n\n- body"
        text = (await self.suggest())["text"]
        self.assertEqual(len(text.splitlines()[0]), 72)
        self.assertIn("- body", text)

    async def test_suggest_with_nothing_staged_answers_error(self):
        self.assertEqual(await self.suggest(), {"error": "Nothing is staged to commit."})
        self.assertEqual(self.seen, [])

    async def test_suggest_without_driver_answers_error(self):
        self.unplug()
        self.assertEqual(await self.suggest(), {"error": "Connect the folder first."})

    async def test_suggest_llm_failure_answers_error(self):
        self.stage_change()
        self.reply = RuntimeError("model down")
        self.assertEqual(await self.suggest(), {"error": "Couldn't write a message. Try again."})


class NovaRuntimeTests(DriverHarness):
    SUMMARY = json.dumps({"summary": "A VAT guide.", "facts": [{"fact": "standard rate 20%", "chunk": "c1"}]})

    async def test_turn_prompt_includes_workspace_nova(self):
        self.ws.execute("nova.note", {"kind": "decision", "text": "use pandas for tables"})
        seen = []
        real = self.llm.__call__

        async def spy(messages, tools, on_text=None):
            seen.append(messages)
            return await real(messages, tools, on_text)

        self.rt.llm = spy
        await self.turn("hi", ("ok", []))
        self.assertIn("- use pandas for tables", seen[0][0]["content"])

    async def test_nova_read_is_answered_by_the_scratchbook(self):
        import fitz
        doc = fitz.open()
        doc.new_page().insert_textbox(fitz.Rect(72, 72, 520, 760), "The standard VAT rate is 20%.", fontsize=11)
        (self.root / "guide.pdf").write_bytes(doc.tobytes())
        await self.turn("what is the rate?", ("", [tool_call("nova_read", {"path": "guide.pdf"}, id="n1")]),
                        (self.SUMMARY, []), ("It is 20%.", []))
        self.assertEqual(len(list((self.root / ".nova" / "files").rglob("*.nova"))), 1)
        steps = [e.payload for e in self.of("agent.step") if e.payload.get("tool") == "nova_read"]
        self.assertEqual(steps[-1]["status"], "done")
        self.assertIn("nova.lookup", [op for op, _ in self.ops])

    async def test_each_turn_leaves_a_session_note(self):
        await self.turn("hello", ("hi there", []))
        await self.until(lambda: self.ws.execute("nova.list", {})["session_notes"])
        notes = self.ws.execute("nova.list", {})["session_notes"]
        self.assertEqual(len(notes), 1)
        self.assertIn("hello", notes[0])
        self.assertIn("hi there", notes[0])
