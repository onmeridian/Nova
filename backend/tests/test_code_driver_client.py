import asyncio
import io
import json
import sys
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stderr
from pathlib import Path

from nova.code.driver.__main__ import main, ws_url
from nova.code.driver.client import DriverState, serve
from nova.code.driver.workspace import Workspace

SID = "cs_test"


class Closed(Exception):
    pass


class FakeSocket:
    """Feeds frames to the driver and records what it sends; ends when the script runs out."""

    def __init__(self, *frames):
        self.inbox = list(frames)  # a {"_sleep": seconds} item pauses the script
        self.sent = []
        self.log = []  # ("recv", type) and ("sent", type, call_id) in order

    async def send(self, text):
        msg = json.loads(text)
        self.sent.append(msg)
        self.log.append(("sent", msg["type"], msg["payload"].get("call_id")))

    async def recv(self):
        await asyncio.sleep(0.05)  # let tool tasks run between frames
        while self.inbox and "_sleep" in self.inbox[0]:
            await asyncio.sleep(self.inbox.pop(0)["_sleep"])
        if not self.inbox:
            await asyncio.sleep(0.5)
            raise Closed()
        item = self.inbox.pop(0)
        self.log.append(("recv", item["type"]))
        return json.dumps(item)


def frame(kind, seq, **payload):
    return {"v": 1, "type": kind, "session_id": SID, "seq": seq, "id": f"id{seq}", "ts": "2026-12-24T00:00:00Z",
            "payload": payload}


class DriverClientTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "a.py").write_bytes(b"print('hi')\n")
        self.ws = Workspace(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def serve(self, *frames, state=None):
        sock = FakeSocket(*frames)
        state = state or DriverState()
        with self.assertRaises(Closed):
            asyncio.run(serve(sock, SID, self.ws, state))
        return sock.sent, state

    def results(self, sent):
        return {m["payload"]["call_id"]: m["payload"] for m in sent if m["type"] == "tool.result"}

    def test_says_hello_with_its_last_seq(self):
        sent, _ = self.serve(state=DriverState(last_seq=7))
        folder = sent[0]["payload"].pop("folder")
        self.assertEqual(len(folder), 32)
        self.assertNotIn(str(self.ws.root), folder)
        self.assertEqual((sent[0]["type"], sent[0]["payload"]), ("hello", {"last_seq": 7}))

    def test_new_epoch_resets_last_seq(self):
        # After a backend restart seq numbers start again: a request at seq 3 must still run.
        welcome = {"v": 1, "type": "welcome", "session_id": SID, "payload": {"epoch": "e2"}}
        request = frame("tool.request", 3, call_id="c1", op="read_file", args={"path": "a.py"})
        sent, state = self.serve(welcome, request, state=DriverState(last_seq=40, epoch="e1"))
        sent[0]["payload"].pop("folder")
        self.assertEqual(sent[0]["payload"], {"last_seq": 40, "epoch": "e1"})
        self.assertIn("c1", self.results(sent))
        self.assertEqual((state.epoch, state.last_seq), ("e2", 3))

    def test_same_epoch_keeps_last_seq(self):
        welcome = {"v": 1, "type": "welcome", "session_id": SID, "payload": {"epoch": "e1"}}
        request = frame("tool.request", 3, call_id="c1", op="read_file", args={"path": "a.py"})
        sent, _ = self.serve(welcome, request, state=DriverState(last_seq=40, epoch="e1"))
        self.assertNotIn("c1", self.results(sent))

    def test_answers_tool_requests(self):
        sent, state = self.serve(
            frame("welcome", None),
            frame("tool.request", 3, call_id="r1", op="read_file", args={"path": "a.py"}),
            frame("tool.request", 4, call_id="r2", op="read_file", args={"path": "../outside"}),
        )
        res = self.results(sent)
        self.assertEqual((res["r1"]["ok"], res["r1"]["data"]["content"]), (True, "print('hi')\n"))
        self.assertEqual((res["r2"]["ok"], res["r2"]["error"]["code"]), (False, "outside_workspace"))
        self.assertEqual(state.last_seq, 4)

    def test_streams_command_output(self):
        cmd = f'"{sys.executable}" -c "print(123)"'
        sent, _ = self.serve(frame("tool.request", 1, call_id="c", op="run_command", args={"command": cmd}))
        outputs = [m["payload"] for m in sent if m["type"] == "tool.output"]
        self.assertTrue(outputs and all(o["call_id"] == "c" for o in outputs))
        self.assertIn("123", "".join(o["text"] for o in outputs))
        self.assertEqual(self.results(sent)["c"]["data"]["exit_code"], 0)

    def test_does_not_run_a_request_twice(self):
        req = frame("tool.request", 5, call_id="w", op="write_file", args={"path": "n.txt", "content": "x"})
        sent, _ = self.serve(req, req, state=DriverState(last_seq=4))
        self.assertEqual([m["payload"]["call_id"] for m in sent if m["type"] == "tool.result"], ["w"])

    def test_ignores_other_frames(self):
        sent, _ = self.serve(frame("run.cancel", 1), frame("pong", None), frame("error", None, code="x"))
        self.assertEqual([m["type"] for m in sent], ["hello"])

    def test_run_cancel_kills_a_running_command(self):
        import time
        cmd = f'"{sys.executable}" -c "import time; time.sleep(30)"'
        begin = time.monotonic()
        sent, _ = self.serve(frame("tool.request", 1, call_id="long", op="run_command", args={"command": cmd}),
                             frame("run.cancel", 2))
        self.assertLess(time.monotonic() - begin, 15)
        self.assertTrue(self.results(sent)["long"]["data"]["killed"])

    def test_stop_before_the_command_has_started_still_kills_it(self):
        import time
        cmd = f'"{sys.executable}" -c "import time; time.sleep(30)"'
        real = self.ws.execute

        def slow_start(*args, **kwargs):  # Stop arrives while the command is still starting
            time.sleep(0.5)
            return real(*args, **kwargs)

        for cancel in (frame("run.cancel", 2), frame("tool.cancel", 2, call_id="long")):
            with self.subTest(cancel=cancel["type"]), mock.patch.object(self.ws, "execute", slow_start):
                begin = time.monotonic()
                sent, state = self.serve(frame("tool.request", 1, call_id="long", op="run_command",
                                               args={"command": cmd}), cancel)
                self.assertLess(time.monotonic() - begin, 15)
                self.assertTrue(self.results(sent)["long"]["data"]["killed"])
                self.assertEqual((state.running, state.cancelled), ({}, set()))

    def test_results_too_big_for_a_frame_become_errors(self):
        (self.root / "big.txt").write_text("x\n" * 400_000, encoding="utf-8")  # 800 KB, ~1.6 MB as JSON
        sent, _ = self.serve(frame("tool.request", 1, call_id="big", op="read_file", args={"path": "big.txt"}))
        res = self.results(sent)["big"]
        self.assertEqual((res["ok"], res["error"]["code"]), (False, "too_large"))

    def test_text_is_sent_without_ascii_escapes(self):
        (self.root / "u.txt").write_text("héllo 世界", encoding="utf-8")
        sock = FakeSocket(frame("tool.request", 1, call_id="u", op="read_file", args={"path": "u.txt"}))
        raw = []
        orig = sock.send

        async def keep(text):
            raw.append(text)
            await orig(text)

        sock.send = keep
        with self.assertRaises(Closed):
            asyncio.run(serve(sock, SID, self.ws, DriverState()))
        self.assertTrue(any("世界" in r for r in raw))

    # ---------- slice 3 ----------
    def test_output_is_batched(self):
        cmd = f'"{sys.executable}" -c "for i in range(5000): print(i)"'
        sent, _ = self.serve(frame("tool.request", 1, call_id="ui-p", op="run_command", args={"command": cmd}))
        outputs = [m for m in sent if m["type"] == "tool.output"]
        self.assertLessEqual(len(outputs), 60)
        self.assertEqual("".join(m["payload"]["text"] for m in outputs).split(), [str(i) for i in range(5000)])

    def test_writes_announce_fs_events(self):
        sock = FakeSocket(
            frame("tool.request", 1, call_id="w", op="write_file", args={"path": "x.txt", "content": "a"}),
            {"_sleep": 0.3},
            frame("tool.request", 2, call_id="e", op="edit_file", args={"path": "x.txt", "old_text": "a", "new_text": "b"}),
            {"_sleep": 0.3},
            frame("tool.request", 3, call_id="bad", op="edit_file", args={"path": "x.txt", "old_text": "zzz", "new_text": "b"}))
        with self.assertRaises(Closed):
            asyncio.run(serve(sock, SID, self.ws, DriverState()))
        events = [m for m in sock.sent if m["type"] == "fs.event"]
        self.assertEqual([e["payload"] for e in events], [{"paths": ["x.txt"], "op": "write"}] * 2)
        order = [(k, c) for _, k, c in (e for e in sock.log if e[0] == "sent")]
        self.assertEqual(order[order.index(("tool.result", "w")) - 1][0], "fs.event")
        self.assertEqual(order[order.index(("tool.result", "e")) - 1][0], "fs.event")
        self.assertEqual(self.results(sock.sent)["bad"]["ok"], False)

    def test_run_cancel_spares_user_commands(self):
        cmd = f'"{sys.executable}" -c "import time; time.sleep(30)"'
        sock = FakeSocket(
            frame("tool.request", 1, call_id="ui-1", op="run_command", args={"command": cmd}),
            frame("tool.request", 2, call_id="agent-1", op="run_command", args={"command": cmd}),
            {"_sleep": 1}, frame("run.cancel", 3), {"_sleep": 3},
            frame("tool.cancel", 4, call_id="ui-1"))
        import time
        begin = time.monotonic()
        with self.assertRaises(Closed):
            asyncio.run(serve(sock, SID, self.ws, DriverState()))
        self.assertLess(time.monotonic() - begin, 20)
        res = self.results(sock.sent)
        self.assertTrue(res["agent-1"]["data"]["killed"])
        self.assertTrue(res["ui-1"]["data"]["killed"])
        log = sock.log
        self.assertLess(log.index(("sent", "tool.result", "agent-1")), log.index(("recv", "tool.cancel")))
        self.assertLess(log.index(("recv", "tool.cancel")), log.index(("sent", "tool.result", "ui-1")))


class DriverCliTests(unittest.TestCase):
    def test_ws_url(self):
        self.assertEqual(ws_url("http://127.0.0.1:5050/", "cs_1", "t k"),
                         "ws://127.0.0.1:5050/api/code/ws/cs_1?role=driver&driver_token=t+k")
        self.assertTrue(ws_url("https://nova.example", "cs_1", "t").startswith("wss://nova.example/"))

    def test_missing_folder_exits_with_a_message(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["--server", "http://x", "--session", "cs_1", "--token", "t", "--folder", "Z:/no/such/dir"])
        self.assertEqual(code, 2)
        self.assertIn("folder", err.getvalue().lower())


if __name__ == "__main__":
    unittest.main()
