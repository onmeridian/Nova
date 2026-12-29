"""Teams uploads go to Blob (like agent uploads) when shared storage is Blob; unchanged otherwise."""

import unittest
from types import SimpleNamespace
from unittest import mock

from nova.integrations.teams import service
from nova.settings import settings


class FakeFile:
    filename = "notes.txt"
    content_type = "text/plain"

    async def download(self):
        return {"bytes": b"hello teams", "filename": "notes.txt", "content_type": "text/plain"}


class TeamsSharedUploadTests(unittest.IsolatedAsyncioTestCase):
    async def run_ingest(self, mode):
        saved = []

        async def save(attachment, **kwargs):
            saved.append(dict(attachment))
            return attachment

        async def normalize(**kwargs):
            return {"file_id": kwargs["file_id"], "filename": kwargs["filename"], "extraction_status": "ok"}

        quota = SimpleNamespace(allowed=True, is_exempt=True, remaining=99)
        stored = {"blob_container": "c", "blob_name": "agent-attachments/alice/f", "blob_url": "https://x/c/f"}
        with mock.patch.object(settings, "NOVA_SHARED_FILES", mode), \
                mock.patch.object(service, "get_daily_file_quota_status", mock.AsyncMock(return_value=quota)), \
                mock.patch.object(service, "enforce_daily_file_quota", mock.AsyncMock()), \
                mock.patch.object(service, "refund_daily_file_quota", mock.AsyncMock()), \
                mock.patch.object(service.InputNormalizer, "normalize_file", side_effect=normalize), \
                mock.patch.object(service.AttachmentStore, "save", side_effect=save), \
                mock.patch.object(service, "write_bytes", return_value="/local/path") as write_bytes, \
                mock.patch.object(service, "store_original", return_value=stored) as store_original:
            await service._process_teams_files([FakeFile()], "alice")
        return saved, write_bytes, store_original

    async def test_teams_upload_goes_to_blob_when_shared(self):
        saved, write_bytes, store_original = await self.run_ingest("blob")
        write_bytes.assert_not_called()
        store_original.assert_called_once()
        self.assertEqual(store_original.call_args.args[0], "alice")
        self.assertEqual(saved[0]["blob_name"], "agent-attachments/alice/f")
        self.assertNotIn("stored_path", saved[0])

    async def test_teams_upload_unchanged_when_off(self):
        saved, write_bytes, store_original = await self.run_ingest("")
        write_bytes.assert_called_once()
        store_original.assert_not_called()
        self.assertEqual(saved[0]["stored_path"], "/local/path")


if __name__ == "__main__":
    unittest.main()
