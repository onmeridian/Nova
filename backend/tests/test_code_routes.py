"""Nova Code REST + session WebSocket: feature flag, ownership, hello/replay, relay and bad frames."""

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from nova.auth.ws_tickets import create_ticket
from nova.settings import settings
from nova.code.protocol import MAX_FRAME_BYTES
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.code.store import MemoryStore, TurnRecord, set_store
from nova.api.routes import code as code_routes

ALICE = "0123456789abcdef01234567"
BOB = "abcdef0123456789abcdef01"
ORIGIN = {"Origin": "https://arena.example"}


class Users:
    async def find_one(self, query):
        if str(query["_id"]) in {ALICE, BOB}:
            return {"_id": query["_id"]}


class SilentLLM:
    """The agent's model for relay tests: never answers, so runs add no events."""

    async def __call__(self, messages, tools, on_text=None):
        await asyncio.Event().wait()


class AnsweringLLM:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def __call__(self, messages, tools, on_text=None):
        content, calls = self.replies.pop(0) if self.replies else ("done", [])
        return {"content": content, "tool_calls": calls, "total_tokens": 1}


class CodeRouteTests(unittest.TestCase):
    def setUp(self):
        patches = [
            patch.object(settings, "JWT_SECRET", "code-tests-only-secret-at-least-32-bytes"),
            patch("nova.auth.dependencies.get_users_collection", return_value=Users()),
            patch("nova.auth.dependencies.is_token_revoked", return_value=False),
            patch.object(settings, "CORS_ORIGINS", ["https://arena.example"]),
            patch.object(settings, "NOVA_CODE_ENABLED", True, create=True),
            patch.object(code_routes, "hub", SessionHub()),
            patch.object(code_routes, "HELLO_TIMEOUT_SECONDS", 2),
        ]
        self.hub = SessionHub()
        patches[5] = patch.object(code_routes, "hub", self.hub)
        self.llm = SilentLLM()
        patches.append(patch.object(code_routes, "get_runtime", lambda: self.runtime))
        self.runtime = SessionRuntime(self.hub, llm=lambda m, t, on_text=None: self.llm(m, t, on_text=on_text))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.store = MemoryStore()
        set_store(self.store)
        self.addCleanup(set_store, None)
        app = FastAPI()
        app.include_router(code_routes.router)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    # ---------- helpers ----------
    def token(self, user=ALICE):
        return jwt.encode({
            "sub": user, "type": "access", "jti": f"jti-{user}", "token_version": 1,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        }, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)

    def auth(self, user=ALICE):
        return {"Authorization": f"Bearer {self.token(user)}"}

    def create(self, user=ALICE, workspace="billing", mode="act"):
        res = self.client.post("/api/code/sessions", json={"workspace": workspace, "mode": mode}, headers=self.auth(user))
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()["session_id"]

    def ticket(self, user=ALICE):
        return self.client.portal.call(create_ticket, self.token(user))

    def connect(self, sid, role="ui", user=ALICE):
        return self.client.websocket_connect(f"/api/code/ws/{sid}?role={role}&ticket={self.ticket(user)}", headers=ORIGIN)

    @staticmethod
    def frame(sid, kind, **payload):
        return json.dumps({"v": 1, "type": kind, "session_id": sid, "payload": payload})

    def hello(self, ws, sid, last_seq=0, **extra):
        ws.send_text(self.frame(sid, "hello", last_seq=last_seq, **extra))
        welcome = ws.receive_json()
        self.assertEqual(welcome["type"], "welcome")
        return welcome

    def expect_refused(self, url, headers=ORIGIN):
        # Accept first, then close 1008: a close before accept reaches browsers as an
        # HTTP 403 handshake failure (close code 1006), which the client would retry forever.
        ws = self.client.websocket_connect(url, headers=headers).__enter__()
        try:
            with self.assertRaises(WebSocketDisconnect) as caught:
                ws.receive_json()
            self.assertEqual(caught.exception.code, 1008)
        finally:
            ws.__exit__(None, None, None)

    def restart_backend(self):
        """A fresh hub and runtime, as after a restart; the store survives."""
        self.hub = SessionHub()
        swap = patch.object(code_routes, "hub", self.hub)
        swap.start()
        self.addCleanup(swap.stop)
        self.runtime = SessionRuntime(self.hub, llm=lambda m, t, on_text=None: self.llm(m, t, on_text=on_text))

    def store_turn(self, sid, index=0, text="add a test"):
        now = datetime.now(timezone.utc)
        events = [{"v": 1, "type": "user.message", "session_id": sid, "id": f"t{index}", "payload": {"text": text}},
                  {"v": 1, "type": "agent.delta", "session_id": sid, "turn_id": f"t{index}",
                   "payload": {"text": "Done.", "message_id": "m1"}}]
        asyncio.run(self.store.save_turn(TurnRecord(
            id=f"t{index}", session_id=sid, owner_id=ALICE, index=index, user_text=text, mode="act",
            messages=[{"role": "user", "content": text}, {"role": "assistant", "content": "Done."}],
            events=events, stop_reason="completed", tokens=5, checkpoint_id=None, started_at=now, ended_at=now)))

    # ---------- tests ----------
    def test_session_survives_a_hub_restart(self):
        sid = self.create()
        self.store_turn(sid)
        self.restart_backend()
        info = self.client.get(f"/api/code/sessions/{sid}", headers=self.auth())
        self.assertEqual(info.status_code, 200)
        self.assertEqual(info.json()["workspace"], "billing")
        with self.connect(sid) as ui:
            welcome = self.hello(ui, sid)
            self.assertTrue(welcome["payload"]["epoch"])
            kinds = [ui.receive_json() for _ in range(3)]
        self.assertEqual([k["type"] for k in kinds], ["user.message", "agent.delta", "turn.stored"])
        self.assertEqual(kinds[2]["payload"], {"turn_id": "t0", "index": 0, "has_checkpoint": False,
                                               "stop_reason": "completed"})
        self.assertEqual(self.runtime._state(sid).history[-1], {"role": "assistant", "content": "Done."})

    def test_hello_with_old_epoch_replays_everything(self):
        sid = self.create()
        with self.connect(sid) as ui:
            epoch = self.hello(ui, sid)["payload"]["epoch"]
            ui.send_text(self.frame(sid, "user.message", text="hi"))
            ui.receive_json()
            ui.receive_json()
        with self.connect(sid) as ui:
            self.hello(ui, sid, last_seq=2, epoch=epoch)
            ui.send_text(self.frame(sid, "ping"))
            self.assertEqual(ui.receive_json()["type"], "pong")  # same epoch: nothing missed
        with self.connect(sid) as ui:
            self.hello(ui, sid, last_seq=2, epoch="old")
            self.assertEqual(ui.receive_json()["seq"], 1)

    def test_list_sessions_is_owner_only_newest_first(self):
        first = self.create(workspace="one")
        second = self.create(workspace="two")
        self.create(user=BOB, workspace="bobs")
        self.store_turn(first)  # activity moves it to the top
        res = self.client.get("/api/code/sessions", headers=self.auth())
        self.assertEqual(res.status_code, 200)
        rows = res.json()["sessions"]
        self.assertEqual([r["session_id"] for r in rows], [first, second])
        self.assertEqual(set(rows[0]), {"session_id", "workspace", "mode", "last_active", "turn_count", "model",
                                        "title", "running", "driver_connected"})
        self.assertEqual(rows[0]["turn_count"], 1)

    def test_other_owner_gets_404_from_store(self):
        sid = self.create()
        self.restart_backend()
        self.assertEqual(self.client.get(f"/api/code/sessions/{sid}", headers=self.auth(BOB)).status_code, 404)
        self.assertIsNone(self.hub.get(sid, ALICE))
        self.expect_refused(f"/api/code/ws/{sid}?role=ui&ticket={self.ticket(BOB)}")

    def test_disabled_returns_404_and_closes(self):
        with patch.object(settings, "NOVA_CODE_ENABLED", False):
            res = self.client.post("/api/code/sessions", json={"workspace": "x"}, headers=self.auth())
            self.assertEqual(res.status_code, 404)
            self.assertEqual(self.client.get("/api/code/sessions/cs_x", headers=self.auth()).status_code, 404)
            self.expect_refused(f"/api/code/ws/cs_x?role=ui&ticket={self.ticket()}")

    def test_create_and_get_session(self):
        res = self.client.post("/api/code/sessions", json={"workspace": "  billing  "}, headers=self.auth())
        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertTrue(body["session_id"].startswith("cs_"))
        self.assertEqual(body["ws_path"], f"/api/code/ws/{body['session_id']}")
        self.assertEqual(body["protocol"], 1)
        info = self.client.get(f"/api/code/sessions/{body['session_id']}", headers=self.auth()).json()
        self.assertEqual(info["workspace"], "billing")
        self.assertEqual(info["mode"], "act")
        self.assertFalse(info["driver_connected"])
        self.assertIn("created", info)

    def test_create_validates_input_and_needs_auth(self):
        self.assertEqual(self.client.post("/api/code/sessions", json={"workspace": "x"}).status_code, 401)
        for body in ({"workspace": ""}, {"workspace": "   "}, {"workspace": "x" * 301}, {"workspace": "x", "mode": "yolo"}):
            self.assertEqual(self.client.post("/api/code/sessions", json=body, headers=self.auth()).status_code, 422, body)

    def test_other_user_cannot_get_or_join_session(self):
        sid = self.create(ALICE)
        self.assertEqual(self.client.get(f"/api/code/sessions/{sid}", headers=self.auth(BOB)).status_code, 404)
        self.expect_refused(f"/api/code/ws/{sid}?role=ui&ticket={self.ticket(BOB)}")
        self.expect_refused(f"/api/code/ws/cs_unknown?role=ui&ticket={self.ticket(ALICE)}")

    def test_socket_needs_token_and_allowed_origin(self):
        sid = self.create()
        self.expect_refused(f"/api/code/ws/{sid}?role=ui")
        self.expect_refused(f"/api/code/ws/{sid}?role=ui&ticket={self.ticket()}", headers={"Origin": "https://evil.example"})

    def test_bad_role_closes(self):
        sid = self.create()
        self.expect_refused(f"/api/code/ws/{sid}?role=admin&ticket={self.ticket()}")
        self.expect_refused(f"/api/code/ws/{sid}?ticket={self.ticket()}")

    def test_hello_welcome_and_ping_pong(self):
        sid = self.create()
        with self.connect(sid) as ws:
            welcome = self.hello(ws, sid)
            self.assertTrue(welcome["payload"].pop("epoch"))
            self.assertEqual(welcome["payload"], {"protocol": 1, "role": "ui", "replay_truncated": False,
                                                  "state": {"driver_connected": False, "running": False}})
            ws.send_text(self.frame(sid, "ping"))
            self.assertEqual(ws.receive_json()["type"], "pong")

    def test_first_frame_must_be_hello(self):
        sid = self.create()
        with self.assertRaises(WebSocketDisconnect) as caught:
            with self.connect(sid) as ws:
                ws.send_text(self.frame(sid, "ping"))
                ws.receive_json()
        self.assertEqual(caught.exception.code, 1008)

    def test_ui_message_reaches_second_ui_and_replays_on_reconnect(self):
        sid = self.create()
        with self.connect(sid) as ui1, self.connect(sid) as ui2:
            self.hello(ui1, sid)
            self.hello(ui2, sid)
            ui1.send_text(self.frame(sid, "user.message", text="add a test"))
            got = ui2.receive_json()
            self.assertEqual((got["type"], got["seq"], got["payload"]["text"]), ("user.message", 1, "add a test"))
            self.assertEqual(ui1.receive_json()["seq"], 1)  # sender's own tabs see it too
        with self.connect(sid) as ui3:
            self.hello(ui3, sid, last_seq=0)
            replayed = ui3.receive_json()
            self.assertEqual((replayed["type"], replayed["seq"]), ("user.message", 1))
            running = ui3.receive_json()  # the run it started announces itself
            self.assertEqual((running["type"], running["seq"], running["payload"]), ("session.state", 2, {"running": True}))
            ui3.send_text(self.frame(sid, "ping"))
            self.assertEqual(ui3.receive_json()["type"], "pong")  # nothing replayed twice
        with self.connect(sid) as ui4:
            self.hello(ui4, sid, last_seq=2)
            ui4.send_text(self.frame(sid, "ping"))
            self.assertEqual(ui4.receive_json()["type"], "pong")  # already seen: no replay

    def test_driver_result_reaches_ui(self):
        sid = self.create()
        with self.connect(sid, "ui") as ui, self.connect(sid, "driver") as drv:
            self.hello(ui, sid)
            self.assertEqual(self.hello(drv, sid)["payload"]["role"], "driver")
            state = ui.receive_json()
            self.assertEqual((state["type"], state["payload"]["driver_connected"]), ("session.state", True))
            info = self.client.get(f"/api/code/sessions/{sid}", headers=self.auth()).json()
            self.assertTrue(info["driver_connected"])
            drv.send_text(self.frame(sid, "tool.result", exit_code=0))
            got = ui.receive_json()
            self.assertEqual((got["type"], got["payload"]["exit_code"]), ("tool.result", 0))
            ui.send_text(self.frame(sid, "run.cancel"))
            self.assertEqual(drv.receive_json()["type"], "run.cancel")
        info = self.client.get(f"/api/code/sessions/{sid}", headers=self.auth()).json()
        self.assertFalse(info["driver_connected"])

    def test_bad_frames_get_error_and_socket_survives(self):
        sid = self.create()
        with self.connect(sid) as ws:
            self.hello(ws, sid)
            for raw, code in [
                ("{", "bad_json"),
                ("x" * (MAX_FRAME_BYTES + 1), "frame_too_large"),
                (json.dumps({"v": 2, "type": "ping", "session_id": sid}), "unsupported_version"),
                (json.dumps({"v": 1, "type": "nope", "session_id": sid}), "bad_envelope"),
            ]:
                ws.send_text(raw)
                err = ws.receive_json()
                self.assertEqual((err["type"], err["payload"]["code"]), ("error", code))
            ws.send_bytes(b"{")
            self.assertEqual(ws.receive_json()["payload"]["code"], "bad_json")
            ws.send_text(self.frame(sid, "ping"))
            self.assertEqual(ws.receive_json()["type"], "pong")

    def test_role_cannot_send_foreign_type(self):
        sid = self.create()
        with self.connect(sid) as ws:
            self.hello(ws, sid)
            for kind in ("tool.result", "welcome", "hello"):
                ws.send_text(self.frame(sid, kind))
                err = ws.receive_json()
                self.assertEqual(err["payload"]["code"], "type_not_allowed", kind)

    def test_queue_overflow_closes_with_retry_code(self):
        sid = self.create()
        with patch.object(code_routes, "QUEUE_SIZE", 1):
            with self.connect(sid) as ui:
                self.hello(ui, sid)
                for _ in range(50):
                    code_routes.hub.publish(sid, code_routes.Envelope(v=1, type="agent.delta", session_id=sid), to="ui")
                with self.assertRaises(WebSocketDisconnect) as caught:
                    while True:
                        ui.receive_json()
                self.assertEqual(caught.exception.code, 1013)
        # Nothing is lost: a reconnect replays everything from the buffer.
        with self.connect(sid) as ui:
            self.hello(ui, sid, last_seq=0)
            seqs = [ui.receive_json()["seq"] for _ in range(50)]
            self.assertEqual(seqs, list(range(1, 51)))

    def test_redis_failure_on_open_socket_tells_the_page(self):
        import redis

        sid = self.create()
        with self.connect(sid) as ui:
            self.hello(ui, sid)
            with patch.object(code_routes.hub, "publish", side_effect=redis.ConnectionError("down")):
                ui.send_text(self.frame(sid, "user.message", text="hi"))
                err = ui.receive_json()
                self.assertEqual((err["type"], err["payload"]["code"], err["payload"]["message"]),
                                 ("error", "live_unavailable", "Live sessions are unavailable right now."))
                with self.assertRaises(WebSocketDisconnect) as caught:
                    ui.receive_json()
        self.assertEqual(caught.exception.code, 1013)

    def test_page_is_told_to_reconnect_when_its_session_left_shared_state(self):
        sid = self.create()
        with patch.object(code_routes, "LOST_TURN_CHECK_SECONDS", 0.05), \
                patch.object(code_routes.hub, "shared", True):
            with self.connect(sid) as ui:
                self.hello(ui, sid)
                with patch.object(code_routes.hub, "epoch", return_value=""):  # Redis lost its data
                    with self.assertRaises(WebSocketDisconnect) as caught:
                        for _ in range(50):
                            ui.receive_json()
        self.assertEqual(caught.exception.code, 1012)

    def test_socket_refused_while_redis_down_says_why(self):
        sid = self.create()
        with patch.object(code_routes, "_live", return_value=False):
            with self.connect(sid) as ui:
                err = ui.receive_json()
                self.assertEqual(err["payload"]["message"], "Live sessions are unavailable right now.")
                with self.assertRaises(WebSocketDisconnect) as caught:
                    ui.receive_json()
        self.assertEqual(caught.exception.code, 1013)

    def test_session_limit_returns_429(self):
        with patch.object(code_routes.hub, "max_per_owner", 2):
            self.create()
            self.create()
            res = self.client.post("/api/code/sessions", json={"workspace": "x"}, headers=self.auth())
            self.assertEqual(res.status_code, 429)
            self.create(BOB)  # other users are unaffected

    def test_frame_for_another_session_is_rejected(self):
        sid = self.create()
        other = self.create()
        with self.connect(sid) as ws, self.connect(other) as watcher:
            self.hello(ws, sid)
            self.hello(watcher, other)
            ws.send_text(self.frame(other, "user.message", text="sneaky"))
            self.assertEqual(ws.receive_json()["payload"]["code"], "session_mismatch")
            watcher.send_text(self.frame(other, "ping"))
            self.assertEqual(watcher.receive_json()["type"], "pong")  # nothing leaked across


    # ---------- driver tokens ----------
    def driver_token(self, sid, user=ALICE):
        res = self.client.post(f"/api/code/sessions/{sid}/driver-token", headers=self.auth(user))
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_driver_token_endpoint_is_owner_only_and_gives_a_command(self):
        sid = self.create()
        body = self.driver_token(sid)
        self.assertEqual(body["expires_in"], 12 * 3600)
        self.assertIn(f"--session {sid}", body["command"])
        self.assertIn(f"--token {body['token']}", body["command"])
        self.assertIn("python -m nova.code.driver --server http://testserver", body["command"])
        res = self.client.post(f"/api/code/sessions/{sid}/driver-token", headers=self.auth(BOB))
        self.assertEqual(res.status_code, 404)

    def test_driver_joins_with_its_token_and_ui_sees_it_come_and_go(self):
        sid = self.create()
        token = self.driver_token(sid)["token"]
        with self.connect(sid, "ui") as ui:
            self.hello(ui, sid)
            with self.client.websocket_connect(f"/api/code/ws/{sid}?role=driver&driver_token={token}") as drv:
                self.assertEqual(self.hello(drv, sid)["payload"]["role"], "driver")
                joined = ui.receive_json()
                self.assertEqual((joined["type"], joined["payload"]["driver_connected"]), ("session.state", True))
            left = ui.receive_json()
            self.assertEqual((left["type"], left["payload"]["driver_connected"]), ("session.state", False))

    def test_driver_token_is_refused_elsewhere(self):
        sid, other = self.create(), self.create()
        token = self.driver_token(sid)["token"]
        self.expect_refused(f"/api/code/ws/{other}?role=driver&driver_token={token}")
        self.expect_refused(f"/api/code/ws/{sid}?role=ui&driver_token={token}")
        self.expect_refused(f"/api/code/ws/{sid}?role=driver&driver_token=forged")


    # ---------- the agent over the socket ----------
    def test_message_runs_the_agent_through_the_driver(self):
        sid = self.create()
        self.llm = AnsweringLLM(
            ("Looking.", [{"id": "c1", "name": "list_dir", "arguments": {}, "raw_arguments": "{}"}]),
            ("There is one file.", []),
        )
        token = self.driver_token(sid)["token"]
        with self.connect(sid, "ui") as ui, \
                self.client.websocket_connect(f"/api/code/ws/{sid}?role=driver&driver_token={token}") as drv:
            self.hello(ui, sid)
            self.hello(drv, sid)
            self.assertEqual(ui.receive_json()["type"], "session.state")
            ui.send_text(self.frame(sid, "user.message", text="what is here?", mode="plan"))
            self.assertEqual(ui.receive_json()["type"], "user.message")
            self.assertEqual(ui.receive_json()["payload"], {"running": True})
            scratch = drv.receive_json()  # each turn first reads the .nova scratchbook
            self.assertEqual((scratch["type"], scratch["payload"]["op"]), ("tool.request", "nova.workspace_read"))
            drv.send_text(self.frame(sid, "tool.result", call_id=scratch["payload"]["call_id"], ok=True,
                                     data={"text": "", "exists": False}))
            notes = drv.receive_json()  # and NOVA.md, if there is one
            self.assertEqual(notes["payload"]["args"], {"path": "NOVA.md"})
            drv.send_text(self.frame(sid, "tool.result", call_id=notes["payload"]["call_id"], ok=False,
                                     error={"code": "not_found", "message": "missing"}))
            for folder in (".claude/skills", ".cursor/skills"):  # then the project's skills
                listing = drv.receive_json()
                self.assertEqual(listing["payload"]["args"]["path"], folder)
                drv.send_text(self.frame(sid, "tool.result", call_id=listing["payload"]["call_id"], ok=False,
                                         error={"code": "not_a_folder", "message": "missing"}))
            frame = ui.receive_json()
            while frame["type"] == "tool.result":
                frame = ui.receive_json()
            self.assertEqual(frame["payload"]["text"], "Looking.")  # with its message_id
            self.assertEqual(ui.receive_json()["payload"]["status"], "running")
            req = drv.receive_json()
            self.assertEqual((req["type"], req["payload"]["op"]), ("tool.request", "list_dir"))
            drv.send_text(self.frame(sid, "tool.result", call_id=req["payload"]["call_id"], ok=True,
                                     data={"entries": [{"path": "a.py"}]}))
            kinds = []
            while not kinds or kinds[-1] != "run.done":
                kinds.append(ui.receive_json()["type"])
            self.assertEqual(kinds, ["tool.result", "agent.step", "agent.delta", "session.state", "run.done"])


    def test_a_new_driver_does_not_replay_old_tool_requests(self):
        sid = self.create()
        token = self.driver_token(sid)["token"]
        old = code_routes.Envelope(v=1, type="tool.request", session_id=sid,
                                   payload={"call_id": "old", "op": "run_command", "args": {"command": "rm x"}})
        self.hub.publish(sid, old, to="driver")
        url = f"/api/code/ws/{sid}?role=driver&driver_token={token}"
        with self.client.websocket_connect(url) as drv:
            self.hello(drv, sid, last_seq=0)
            drv.send_text(self.frame(sid, "ping"))
            self.assertEqual(drv.receive_json()["type"], "pong")  # nothing old was replayed
        with self.client.websocket_connect(url) as drv:
            self.hello(drv, sid, last_seq=0)
            new = code_routes.Envelope(v=1, type="tool.request", session_id=sid, payload={"call_id": "new"})
            self.hub.publish(sid, new, to="driver")
            self.assertEqual(drv.receive_json()["payload"]["call_id"], "new")  # live requests still arrive


    def test_welcome_carries_the_current_state(self):
        sid = self.create()
        with self.connect(sid, "ui") as ui:
            welcome = self.hello(ui, sid)
            self.assertEqual(welcome["payload"]["state"], {"driver_connected": False, "running": False})

    def test_only_one_driver_per_session(self):
        sid = self.create()
        token = self.driver_token(sid)["token"]
        url = f"/api/code/ws/{sid}?role=driver&driver_token={token}"
        with self.client.websocket_connect(url) as first:
            self.hello(first, sid)
            with self.assertRaises(WebSocketDisconnect) as ctx:
                with self.client.websocket_connect(url) as second:
                    second.receive_json()
            self.assertEqual(ctx.exception.code, code_routes.DRIVER_ALREADY_CONNECTED)
            first.send_text(self.frame(sid, "ping"))
            self.assertEqual(first.receive_json()["type"], "pong")  # the first one is untouched


    # ---------- slice 3: the page asks the driver directly ----------
    def test_page_requests_are_checked_before_forwarding(self):
        sid = self.create()
        with self.connect(sid, "ui") as ui, self.connect(sid, "driver") as drv:
            self.hello(ui, sid)
            self.hello(drv, sid)
            self.assertEqual(ui.receive_json()["type"], "session.state")  # driver joined
            bad = [dict(call_id="ui-1", op="edit_file", args={}),
                   dict(call_id="agent-1", op="read_file", args={"path": "a"}),
                   dict(call_id="ui-" + "x" * 98, op="read_file", args={"path": "a"}),
                   dict(call_id=7, op="read_file", args={"path": "a"})]
            for payload in bad:
                ui.send_text(self.frame(sid, "tool.request", **payload))
                self.assertEqual(ui.receive_json()["payload"]["code"], "bad_request")
            drv.send_text(self.frame(sid, "ping"))
            self.assertEqual(drv.receive_json()["type"], "pong")  # nothing bad reached the driver
            ui.send_text(self.frame(sid, "tool.request", call_id="ui-ok", op="list_dir", args={"path": "."}))
            got = drv.receive_json()
            self.assertEqual((got["type"], got["payload"]["call_id"]), ("tool.request", "ui-ok"))
            ui.send_text(self.frame(sid, "tool.cancel", call_id="ui-ok"))
            self.assertEqual(drv.receive_json()["type"], "tool.cancel")

    def test_page_may_call_git_ops_but_not_checkpoints(self):
        self.assertTrue({"git.status", "git.file_versions", "git.diff", "git.stage", "git.unstage", "git.commit",
                         "git.branches", "git.switch", "git.create_branch", "git.push", "git.remote",
                         "git.init"} <= code_routes.PAGE_OPS)
        self.assertFalse(any(op.startswith("checkpoint.") for op in code_routes.PAGE_OPS))
        self.assertIn(code_routes.MessageType.CODE_COMMIT_SUGGEST, code_routes.ROLE_SENDS["ui"])

    def test_page_may_read_and_save_nova_notes(self):
        self.assertTrue({"nova.workspace_read", "nova.workspace_write", "nova.list"} <= code_routes.PAGE_OPS)
        for op in ("nova.read", "nova.store", "nova.source", "nova.forget", "nova.note", "nova.session_note"):
            self.assertNotIn(op, code_routes.PAGE_OPS)

    def test_ui_command_result_is_replayed_but_file_results_are_not(self):
        sid = self.create()
        with self.connect(sid, "ui") as ui, self.connect(sid, "driver") as drv:
            self.hello(ui, sid)
            self.hello(drv, sid)
            ui.receive_json()  # driver joined
            ui.send_text(self.frame(sid, "tool.request", call_id="ui-1", op="read_file", args={"path": "a"}))
            ui.send_text(self.frame(sid, "tool.request", call_id="ui-2", op="run_command", args={"command": "x"}))
            drv.receive_json(), drv.receive_json()
            drv.send_text(self.frame(sid, "tool.output", call_id="ui-2", text="hi\n"))
            drv.send_text(self.frame(sid, "tool.result", call_id="ui-1", ok=True, data={"content": "secret-ish"}))
            drv.send_text(self.frame(sid, "tool.result", call_id="ui-2", ok=True, data={"exit_code": 0}))
            live = [ui.receive_json()["payload"].get("call_id") for _ in range(3)]
            self.assertEqual(live, ["ui-2", "ui-1", "ui-2"])  # live page gets all of it
        with self.connect(sid, "ui") as again:
            self.hello(again, sid, last_seq=0)
            replayed = []
            again.send_text(self.frame(sid, "ping"))
            while True:
                msg = again.receive_json()
                if msg["type"] == "pong":
                    break
                replayed.append((msg["type"], msg["payload"].get("call_id")))
            self.assertIn(("tool.result", "ui-2"), replayed)
            self.assertNotIn(("tool.result", "ui-1"), replayed)
            self.assertNotIn(("tool.output", "ui-2"), replayed)
            self.assertFalse(any(kind == "tool.request" for kind, _ in replayed))


if __name__ == "__main__":
    unittest.main()
