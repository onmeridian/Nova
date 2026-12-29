"""@file mentions and pasted screenshots in Nova Code."""

import asyncio
import base64
import json
import tempfile
import unittest
from unittest.mock import patch

from nova.code import attachments
from nova.code.protocol import Envelope
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.code.store import MemoryStore
from nova.llm.policy import ResolvedModel

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBP" + b"0" * 32


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(attachments, "LOCAL_DIR", folder.name)
        patcher.start()
        self.addCleanup(patcher.stop)


class ImageStoreTests(Folder):
    def test_only_the_three_formats_by_their_bytes(self):
        for data, mime in ((PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")):
            image_id = attachments.save_image("alice", "cs_1", data)
            self.assertEqual(attachments.load_image("alice", "cs_1", image_id), (mime, data))
        for bad in (b"GIF89a....", b"<svg/>", b""):
            with self.assertRaises(ValueError):
                attachments.save_image("alice", "cs_1", bad)
        with self.assertRaises(ValueError):
            attachments.save_image("alice", "cs_1", PNG + b"0" * (5 * 1024 * 1024))

    def test_another_user_or_session_cannot_load_it(self):
        image_id = attachments.save_image("alice", "cs_1", PNG)
        self.assertIsNone(attachments.load_image("bob", "cs_1", image_id))
        self.assertIsNone(attachments.load_image("alice", "cs_2", image_id))
        self.assertIsNone(attachments.load_image("alice", "cs_1", "../../etc/passwd"))


class PayloadTests(unittest.TestCase):
    def test_limits(self):
        ok = attachments.check_payload({"files": ["a.py"] * 5, "images": ["img_" + "0" * 24] * 4})
        self.assertEqual((len(ok[0]), len(ok[1])), (1, 1))  # repeats are sent once
        for payload in ({"files": [f"{n}.py" for n in range(6)]}, {"files": "a.py"}, {"files": [{"path": "a"}]},
                        {"images": [f"img_{n:024d}" for n in range(5)]}, {"images": ["nope"]}):
            with self.subTest(payload=str(payload)[:40]), self.assertRaises(ValueError):
                attachments.check_payload(payload)


class ExpandTests(unittest.TestCase):
    def history(self):
        def turn(n):
            return {"role": "user", "content": [{"type": "text", "text": f"t{n}"},
                                                {"type": "image_ref", "image_id": f"i{n}"}]}
        return [turn(1), {"role": "assistant", "content": "a"}, turn(2), turn(3)]

    def test_only_the_latest_two_turns_carry_the_picture(self):
        history = self.history()
        sent = attachments.expand_images(history, lambda i: ("image/png", i.encode()))
        self.assertEqual(sent[0]["content"][1], {"type": "text", "text": "[image shared earlier]"})
        url = sent[2]["content"][1]["image_url"]["url"]
        self.assertEqual(url, "data:image/png;base64," + base64.b64encode(b"i2").decode())
        self.assertEqual(sent[3]["content"][1]["type"], "image_url")
        self.assertEqual(history[3]["content"][1]["type"], "image_ref")  # history keeps only the reference

    def test_a_model_without_image_support_gets_none(self):
        sent = attachments.expand_images(self.history(), lambda i: ("image/png", b"x"), supported=False)
        self.assertNotIn("image_url", json.dumps(sent))


class TurnTests(Folder, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.hub = SessionHub()
        self.session = self.hub.create("alice", "demo")
        self.seen, self.events = [], []
        self.files = {"a.py": "print(1)\n", "big.txt": "x" * (200 * 1024 + 1)}

        async def llm(messages, tools, on_text=None):
            self.seen.append(messages)
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        self.store = MemoryStore()
        self.runtime = SessionRuntime(self.hub, llm=llm, store=self.store)

        async def driver(sid, op, args, call_id=None):
            if op == "read_file" and args["path"] in self.files:
                return {"ok": True, "data": {"content": self.files[args["path"]], "sha256": "s"}}
            return {"ok": False, "error": {"code": "not_found", "message": "No such file."}}

        self.runtime.call_driver = driver
        self.hub.has_role = lambda sid, role: True
        self.hub.subscribe(self.session.id, "ui", self.events.append)

    async def send(self, **payload):
        self.runtime.on_event(self.session, Envelope(v=1, type="user.message", session_id=self.session.id,
                                                     payload={"text": "look", **payload}), "ui")
        for _ in range(200):
            if any(e.type.value in ("run.done", "error") for e in self.events):
                return
            await asyncio.sleep(0.01)
        self.fail([e.type.value for e in self.events])

    def done(self):
        return next(e.payload for e in self.events if e.type.value == "run.done")

    async def test_a_mentioned_file_goes_in_with_the_message(self):
        await self.send(files=["a.py"])
        content = self.seen[0][-1]["content"]
        self.assertIn("look", content)
        self.assertIn('<file path="a.py">\nprint(1)\n', content)

    async def test_a_file_over_the_limit_stops_the_turn_before_the_model(self):
        await self.send(files=["big.txt"])
        self.assertEqual(self.seen, [])
        self.assertIn("200 KB", self.done()["message"])

    async def test_a_missing_file_says_which(self):
        await self.send(files=["gone.py"])
        self.assertIn("gone.py", self.done()["message"])

    async def test_six_files_are_refused(self):
        await self.send(files=[f"{n}.py" for n in range(6)])
        self.assertEqual(self.events[-1].payload["code"], "bad_message")

    async def test_the_picture_reaches_the_model_but_not_the_stored_turn(self):
        image_id = attachments.save_image("alice", self.session.id, PNG)
        await self.send(images=[image_id])
        self.assertIn(base64.b64encode(PNG).decode(), json.dumps(self.seen[0]))
        await asyncio.sleep(0.05)
        stored = await self.store.list_turns(self.session.id)
        self.assertIn(image_id, json.dumps(stored[0].messages))
        self.assertNotIn(base64.b64encode(PNG).decode(), json.dumps(stored[0].messages))

    async def test_a_model_that_cannot_read_images_refuses(self):
        async def chosen(owner, stored):
            return ResolvedModel(id="nova:openai:x", label="x", provider="openai", name="x", source="nova",
                                 supports_images=False)

        image_id = attachments.save_image("alice", self.session.id, PNG)
        with patch("nova.code.runtime._model_for", chosen):
            await self.send(images=[image_id])
        self.assertEqual(self.seen, [])
        self.assertIn("can't read images", self.done()["message"])


if __name__ == "__main__":
    unittest.main()
