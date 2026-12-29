"""The shared file store: a local folder or Blob (a fake container here; tests never touch the real account)."""

import os
import tempfile
import unittest
from unittest import mock

from azure.core.exceptions import ResourceNotFoundError

from nova.settings import settings
from nova.storage import shared_files
from nova.storage.shared_files import BlobStore, LocalStore, key


class _Download:
    def __init__(self, data):
        self.data = data

    def readall(self):
        return self.data


class FakeContainer:
    def __init__(self):
        self.blobs = {}
        self.counter = 0

    def upload_blob(self, name, data, overwrite=False):
        self.counter += 1
        self.blobs[name] = (bytes(data), f"etag-{self.counter}")

    def download_blob(self, name):
        if name not in self.blobs:
            raise ResourceNotFoundError("missing")
        return _Download(self.blobs[name][0])

    def delete_blob(self, name):
        if name not in self.blobs:
            raise ResourceNotFoundError("missing")
        del self.blobs[name]

    def get_blob_client(self, name):
        container = self

        class Client:
            def get_blob_properties(self):
                if name not in container.blobs:
                    raise ResourceNotFoundError("missing")
                return {"etag": container.blobs[name][1]}

        return Client()


class StoreContract:
    def make(self):
        raise NotImplementedError

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = self.make()

    def test_round_trip(self):
        k = key("pages", "alice", "f1.pages.json")
        self.assertIsNone(self.store.get(k))
        self.store.put(k, b"hello")
        self.assertEqual(self.store.get(k), b"hello")
        self.store.delete(k)
        self.assertIsNone(self.store.get(k))
        self.store.delete(k)  # deleting a missing key is fine

    def test_fetch_if_changed_downloads_only_on_change(self):
        k = key("sqldb", "alice", "sales.db")
        local = os.path.join(self.tmp, "cache", "sales.db")
        self.assertIsNone(self.store.fetch_if_changed(k, local, None))
        self.store.put(k, b"v1")
        first = self.store.fetch_if_changed(k, local, None)
        with open(local, "rb") as fh:
            self.assertEqual(fh.read(), b"v1")
        os.utime(local, (1_000_000, 1_000_000))
        self.assertEqual(self.store.fetch_if_changed(k, local, first), first)
        self.assertEqual(os.stat(local).st_mtime, 1_000_000)  # same ETag: not downloaded again
        self.store.put(k, b"v2-longer")
        second = self.store.fetch_if_changed(k, local, first)
        self.assertNotEqual(second, first)
        with open(local, "rb") as fh:
            self.assertEqual(fh.read(), b"v2-longer")


class LocalStoreTests(StoreContract, unittest.TestCase):
    def make(self):
        return LocalStore(os.path.join(self.tmp, "shared"))

    def test_local_store_never_writes_outside_its_root(self):
        with self.assertRaises(ValueError):
            self.store.put("../escape", b"x")
        with self.assertRaises(ValueError):
            self.store.put("/abs/path", b"x")


class BlobStoreTests(StoreContract, unittest.TestCase):
    def make(self):
        self.container = FakeContainer()
        return BlobStore(self.container)

    def test_blob_store_uses_prefix(self):
        self.store.put(key("outputs", "alice", "r.md"), b"x")
        self.assertEqual(list(self.container.blobs), ["nova-shared/outputs/alice/r.md"])


class KeyTests(unittest.TestCase):
    def test_keys_cannot_escape_their_folder(self):
        self.assertEqual(key("pages", "../bob", "x.json"), "pages/bob/x.json")
        self.assertEqual(key("pages", "alice", "a/b\\c..d.json"), "pages/alice/a_b_c_d.json")
        for user, name in (("", "x"), ("..", "x"), ("alice", ""), ("alice", "..")):
            with self.assertRaises(ValueError, msg=(user, name)):
                key("pages", user, name)
        with self.assertRaises(ValueError):
            key("secrets", "alice", "x")

    def test_disabled_by_default(self):
        with mock.patch.object(settings, "NOVA_SHARED_FILES", ""):
            shared_files.reset_store()
            self.assertFalse(shared_files.enabled())
            with self.assertRaises(RuntimeError):
                shared_files.get_store()

    def test_local_mode_uses_the_shared_dir(self):
        tmp = tempfile.mkdtemp()
        with mock.patch.object(settings, "NOVA_SHARED_FILES", "local"), mock.patch.object(settings, "NOVA_SHARED_DIR", tmp):
            shared_files.reset_store()
            self.addCleanup(shared_files.reset_store)
            self.assertTrue(shared_files.enabled())
            shared_files.get_store().put(key("pages", "alice", "f.json"), b"x")
            self.assertTrue(os.path.isfile(os.path.join(tmp, "pages", "alice", "f.json")))


if __name__ == "__main__":
    unittest.main()
