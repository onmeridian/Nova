import asyncio
import hashlib
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from nova.code.driver import workspace as ws_mod
from nova.code.driver.client import DriverState, serve
from nova.code.driver.workspace import Workspace, WorkspaceError

CK1, CK2 = "ck_" + "1" * 16, "ck_" + "2" * 16


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "a.py").write_bytes(b"one\r\n")
        self.ws = Workspace(self.root)

    def refused(self, code, fn, *args, **kwargs):
        with self.assertRaises(WorkspaceError) as caught:
            fn(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def agent_write(self, ck, path, data: bytes):
        self.ws.execute("checkpoint.save", {"checkpoint_id": ck, "path": path})
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)  # as write_file does
        (self.root / path).write_bytes(data)
        self.ws.execute("checkpoint.note_after", {"checkpoint_id": ck, "path": path, "sha256": sha(data)})

    def test_nova_folder_is_protected(self):
        self.agent_write(CK1, "a.py", b"two\r\n")
        listed = [e["path"] for e in self.ws.list_dir(".", 3)["entries"]]
        self.assertFalse(any(p.startswith(".nova") for p in listed))
        self.refused("protected_path", self.ws.read_file, ".nova/checkpoints/.gitignore")
        self.refused("protected_path", self.ws.write_file, ".nova/x", "y")
        self.refused("protected_path", self.ws.edit_file, ".nova/checkpoints/.gitignore", "*", "")
        self.refused("protected_path", self.ws.search, "x", ".nova")
        self.refused("protected_path", self.ws.run_command, "dir", cwd=".nova")
        self.assertEqual(self.ws.search("\\*")["matches"], [])

    def test_save_copies_once_per_turn(self):
        self.agent_write(CK1, "a.py", b"two\r\n")
        self.agent_write(CK1, "a.py", b"three\r\n")
        root = self.root / ".nova" / "checkpoints"
        self.assertEqual((root / ".gitignore").read_text(), "*")
        manifest = json.loads((root / CK1 / "manifest.json").read_text())
        self.assertEqual(len(manifest["entries"]), 1)
        self.ws.execute("checkpoint.restore", {"checkpoint_ids": [CK1], "include_changed": []})
        self.assertEqual((self.root / "a.py").read_bytes(), b"one\r\n")

    def test_save_records_missing_files(self):
        self.agent_write(CK1, "new/b.py", b"hi")
        plan = self.ws.execute("checkpoint.plan", {"checkpoint_ids": [CK1]})
        self.assertEqual(plan["delete"], ["new/b.py"])
        result = self.ws.execute("checkpoint.restore", {"checkpoint_ids": [CK1], "include_changed": []})
        self.assertEqual(result["deleted"], ["new/b.py"])
        self.assertFalse((self.root / "new/b.py").exists())

    def test_bad_checkpoint_id_is_refused(self):
        for bad in ("../x", "ck_XYZ", "ck_" + "1" * 15):
            self.refused("bad_arguments", self.ws.execute, "checkpoint.save", {"checkpoint_id": bad, "path": "a.py"})

    def test_large_file_is_refused(self):
        with mock.patch.object(ws_mod, "MAX_CHECKPOINT_FILE_BYTES", 3):
            self.refused("too_large", self.ws.execute, "checkpoint.save", {"checkpoint_id": CK1, "path": "a.py"})

    def test_restore_puts_bytes_back_from_the_oldest_copy(self):
        (self.root / "bin.dat").write_bytes(b"\x00\xff\r\n")
        self.agent_write(CK1, "a.py", b"two\r\n")
        self.agent_write(CK1, "bin.dat", b"x")
        self.agent_write(CK2, "a.py", b"three\r\n")
        result = self.ws.execute("checkpoint.restore", {"checkpoint_ids": [CK1, CK2], "include_changed": []})
        self.assertEqual(sorted(result["restored"]), ["a.py", "bin.dat"])
        self.assertEqual((self.root / "a.py").read_bytes(), b"one\r\n")
        self.assertEqual((self.root / "bin.dat").read_bytes(), b"\x00\xff\r\n")

    def test_plan_flags_user_change_after_last_write(self):
        self.agent_write(CK1, "a.py", b"two\r\n")
        (self.root / "a.py").write_bytes(b"mine\r\n")
        plan = self.ws.execute("checkpoint.plan", {"checkpoint_ids": [CK1]})
        self.assertEqual((plan["restore"], plan["changed_since"]), (["a.py"], ["a.py"]))
        skipped = self.ws.execute("checkpoint.restore", {"checkpoint_ids": [CK1], "include_changed": []})
        self.assertEqual(skipped["skipped"], ["a.py"])
        self.assertEqual((self.root / "a.py").read_bytes(), b"mine\r\n")
        self.ws.execute("checkpoint.restore", {"checkpoint_ids": [CK1], "include_changed": ["a.py"]})
        self.assertEqual((self.root / "a.py").read_bytes(), b"one\r\n")

    def test_plan_flags_edits_between_turns(self):
        self.agent_write(CK1, "a.py", b"two\r\n")
        (self.root / "a.py").write_bytes(b"mine\r\n")  # the user, between the turns
        self.agent_write(CK2, "a.py", b"three\r\n")
        plan = self.ws.execute("checkpoint.plan", {"checkpoint_ids": [CK1, CK2]})
        self.assertEqual(plan["changed_since"], ["a.py"])
        self.assertEqual(self.ws.execute("checkpoint.plan", {"checkpoint_ids": [CK2]})["changed_since"], [])

    def test_restore_reports_failures(self):
        (self.root / "b.py").write_bytes(b"b")
        self.agent_write(CK1, "a.py", b"two\r\n")
        self.agent_write(CK1, "b.py", b"bb")
        real = Path.write_bytes

        def flaky(path, data):
            if path.name == "a.py":
                raise PermissionError("locked")
            return real(path, data)

        with mock.patch.object(Path, "write_bytes", flaky):
            result = self.ws.execute("checkpoint.restore", {"checkpoint_ids": [CK1], "include_changed": []})
        self.assertEqual([f["path"] for f in result["failed"]], ["a.py"])
        self.assertEqual(result["restored"], ["b.py"])

    def test_missing_checkpoint_is_an_error_not_an_empty_plan(self):
        self.agent_write(CK1, "a.py", b"two\r\n")
        shutil.rmtree(self.root / ".nova")
        self.refused("missing_checkpoint", self.ws.execute, "checkpoint.plan", {"checkpoint_ids": [CK1]})
        self.refused("missing_checkpoint", self.ws.execute, "checkpoint.restore",
                     {"checkpoint_ids": [CK1], "include_changed": []})
        self.assertEqual(self.ws.execute("checkpoint.drop", {"checkpoint_ids": [CK1]})["dropped"], 0)

    def test_drop_and_sweep(self):
        self.agent_write(CK1, "a.py", b"two\r\n")
        self.agent_write(CK2, "a.py", b"three\r\n")
        self.assertEqual(self.ws.execute("checkpoint.drop", {"checkpoint_ids": [CK1]})["dropped"], 1)
        root = self.root / ".nova" / "checkpoints"
        self.assertFalse((root / CK1).exists())
        manifest = json.loads((root / CK2 / "manifest.json").read_text())
        manifest["created"] = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
        (root / CK2 / "manifest.json").write_text(json.dumps(manifest))
        self.assertEqual(self.ws.sweep_checkpoints(), 1)
        self.assertFalse((root / CK2).exists())


class FakeSocket:
    def __init__(self, items):
        self.items = list(items)
        self.sent = []

    async def send(self, text):
        self.sent.append(json.loads(text))

    async def recv(self):
        await asyncio.sleep(0.05)
        if not self.items:
            raise ConnectionError("closed")
        return json.dumps(self.items.pop(0))


class ClientCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "a.py").write_bytes(b"one")
        self.ws = Workspace(self.root)

    def run_serve(self, items):
        sock = FakeSocket(items)
        with self.assertRaises(ConnectionError):
            asyncio.run(serve(sock, "cs_1", self.ws, DriverState()))
        return sock.sent

    def test_checkpoint_restore_announces_fs_event(self):
        self.ws.execute("checkpoint.save", {"checkpoint_id": CK1, "path": "a.py"})
        (self.root / "a.py").write_bytes(b"two")
        self.ws.execute("checkpoint.note_after", {"checkpoint_id": CK1, "path": "a.py", "sha256": sha(b"two")})
        sent = self.run_serve([{"type": "tool.request", "seq": 1, "payload": {
            "call_id": "c1", "op": "checkpoint.restore", "args": {"checkpoint_ids": [CK1], "include_changed": []}}}])
        kinds = [m["type"] for m in sent]
        self.assertLess(kinds.index("fs.event"), kinds.index("tool.result"))
        self.assertEqual(sent[kinds.index("fs.event")]["payload"]["paths"], ["a.py"])

    def test_driver_sweeps_on_connect(self):
        with mock.patch.object(Workspace, "sweep_checkpoints", return_value=0) as sweep:
            self.run_serve([])
        sweep.assert_called_once()


if __name__ == "__main__":
    unittest.main()
