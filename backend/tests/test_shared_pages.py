"""Page text sidecars through the shared store: written on one copy, read on another."""

import json
import os
import tempfile
import unittest
from unittest import mock

from nova.files import store
from nova.settings import settings
from nova.storage import shared_files

PAGES = [{"page": 1, "text": "Hello", "ocr": False}, {"page": 2, "text": "World", "ocr": True}]


class SharedPagesTests(unittest.TestCase):
    def setUp(self):
        self.shared = tempfile.mkdtemp()
        self.copy_a, self.copy_b = tempfile.mkdtemp(), tempfile.mkdtemp()
        shared_files.reset_store()
        self.addCleanup(shared_files.reset_store)

    def as_copy(self, uploads, mode="local"):
        return (mock.patch.object(store, "UPLOADS_DIR", uploads),
                mock.patch.object(settings, "NOVA_SHARED_FILES", mode),
                mock.patch.object(settings, "NOVA_SHARED_DIR", self.shared))

    def run_as(self, uploads, fn, mode="local"):
        a, b, c = self.as_copy(uploads, mode)
        with a, b, c:
            shared_files.reset_store()
            return fn()

    def test_pages_written_on_one_copy_are_read_on_another(self):
        self.run_as(self.copy_a, lambda: store.write_pages("alice", "f1", PAGES))
        got = self.run_as(self.copy_b, lambda: store.read_pages("alice", "f1"))
        self.assertEqual([p["text"] for p in got], ["Hello", "World"])

    def test_ownership_check_still_applies(self):
        k = shared_files.key("pages", "alice", "f1.pages.json")
        shared_files.LocalStore(self.shared).put(k, json.dumps(
            {"schema_version": 1, "file_id": "f1", "user_id": "bob", "pages": PAGES}).encode())
        self.assertIsNone(self.run_as(self.copy_b, lambda: store.read_pages("alice", "f1")))

    def test_delete_removes_shared_copy(self):
        self.run_as(self.copy_a, lambda: store.write_pages("alice", "f1", PAGES))
        self.run_as(self.copy_b, lambda: store.delete_pages("alice", "f1"))
        self.assertIsNone(self.run_as(self.copy_a, lambda: store.read_pages("alice", "f1")))

    def test_storage_error_reads_as_no_pages(self):
        # a Blob hiccup must not fail the chat request: retrieval falls back as for a missing sidecar
        from azure.core.exceptions import ServiceRequestError

        self.run_as(self.copy_a, lambda: store.write_pages("alice", "f1", PAGES))

        def failing_read():
            with mock.patch.object(shared_files.LocalStore, "get", side_effect=ServiceRequestError("network down")):
                return store.read_pages("alice", "f1")

        self.assertIsNone(self.run_as(self.copy_b, failing_read))

    def test_disabled_keeps_todays_path(self):
        path = self.run_as(self.copy_a, lambda: store.write_pages("alice", "f1", PAGES), mode="")
        self.assertEqual(path, self.run_as(self.copy_a, lambda: store.pages_path("alice", "f1"), mode=""))
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.listdir(self.shared), [])


if __name__ == "__main__":
    unittest.main()
