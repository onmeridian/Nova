"""Document search on a Chroma server (CHROMA_HOST), tested against `chroma run` from the installed package."""

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from nova.memory import vector_store
from nova.settings import settings

CHROMA = os.path.join(os.path.dirname(sys.executable), "chroma.exe" if os.name == "nt" else "chroma")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(case, port):
    if not os.path.exists(CHROMA):
        case.skipTest("chroma CLI not installed")
    path = tempfile.mkdtemp()
    proc = subprocess.Popen([CHROMA, "run", "--path", path, "--host", "127.0.0.1", "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop():
        proc.kill()
        proc.wait(10)
        shutil.rmtree(path, ignore_errors=True)

    case.addCleanup(stop)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return proc
        except OSError:
            time.sleep(0.2)
    case.skipTest("chroma server did not start")


class ChromaServerTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        for patcher in (mock.patch.object(settings, "CHROMA_HOST", "127.0.0.1"),
                        mock.patch.object(settings, "CHROMA_PORT", self.port)):
            patcher.start()
            self.addCleanup(patcher.stop)
        vector_store.reset_client()
        self.addCleanup(vector_store.reset_client)

    def test_uses_http_client_when_host_set(self):
        start_server(self, self.port)
        client = vector_store._get_client()
        self.assertIsNotNone(client)
        self.assertNotIsInstance(client, type(None))
        client.get_or_create_collection("shared_test").add(ids=["a"], embeddings=[[0.1, 0.2, 0.3]], documents=["hello"])
        vector_store.reset_client()  # as another backend copy
        other = vector_store._get_client()
        self.assertIsNot(other, client)
        self.assertEqual(other.get_or_create_collection("shared_test").get(ids=["a"])["documents"], ["hello"])

    def test_unreachable_server_disables_search_without_crashing(self):
        with self.assertLogs(vector_store.logger, level="ERROR") as logs:
            self.assertIsNone(vector_store._get_client())
            self.assertIsNone(vector_store._get_client())  # no second attempt, no second error, within 30 s
        self.assertEqual(len(logs.records), 1)
        self.assertFalse(vector_store.ChromaDocumentStore.is_available())

    def test_remote_client_retries_after_failure(self):
        now = [1000.0]
        with mock.patch.object(vector_store, "_clock", lambda: now[0]):
            self.assertIsNone(vector_store._get_client())
            self.assertFalse(vector_store.ChromaDocumentStore.is_available())
            start_server(self, self.port)
            self.assertIsNone(vector_store._get_client())  # still inside the 30 s wait
            now[0] += 31
            self.assertIsNotNone(vector_store._get_client())
            self.assertTrue(vector_store.ChromaDocumentStore.is_available())


if __name__ == "__main__":
    unittest.main()
