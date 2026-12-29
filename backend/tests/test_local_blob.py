"""Uploads are saved on disk when no Azure storage string is set."""

import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError

from nova.storage import blob_utils
from nova.storage.local_blob import LocalBlobService


def blob(service, name, container="user-uploads"):
    return service.get_blob_client(container, name)


def test_round_trip_and_delete(tmp_path):
    with LocalBlobService(str(tmp_path)) as service:
        target = blob(service, "alice/report.txt")
        target.upload_blob(b"hello")
        assert target.download_blob().readall() == b"hello"
        assert target.url.startswith("file:")
        target.delete_blob()
        with pytest.raises(ResourceNotFoundError):
            target.download_blob()
        with pytest.raises(ResourceNotFoundError):
            target.delete_blob()


def test_upload_does_not_overwrite_unless_asked(tmp_path):
    target = blob(LocalBlobService(str(tmp_path)), "alice/a.txt")
    target.upload_blob(b"one")
    with pytest.raises(ResourceExistsError):
        target.upload_blob(b"two")
    target.upload_blob(b"two", overwrite=True)
    assert target.download_blob().readall() == b"two"


def test_listing_is_limited_to_the_prefix(tmp_path):
    service = LocalBlobService(str(tmp_path))
    container = service.get_container_client("user-uploads")
    container.upload_blob("alice/a.txt", b"12345")
    container.upload_blob("bob/a.txt", b"1")
    found = [(item.name, item.size) for item in container.list_blobs(name_starts_with="alice/")]
    assert found == [("alice/a.txt", 5)]
    assert len(list(container.list_blobs())) == 2


@pytest.mark.parametrize("name", ["../escape.txt", "alice/../../escape.txt", "/etc/x", "C:/x", "a\\..\\..\\x", ""])
def test_names_cannot_leave_the_folder(tmp_path, name):
    with pytest.raises(ValueError):
        blob(LocalBlobService(str(tmp_path / "store")), name).upload_blob(b"x")
    assert not (tmp_path / "escape.txt").exists()


def test_app_uses_the_local_folder_without_azure(tmp_path, monkeypatch):
    monkeypatch.setattr(blob_utils, "CONNECTION_STRING", "")
    monkeypatch.setattr(blob_utils.settings, "LOCAL_STORAGE_DIR", str(tmp_path))
    url = blob_utils.upload_blob_from_file("alice/a.txt", b"hi")
    assert url.startswith("file:")
    assert (tmp_path / "user-uploads" / "alice" / "a.txt").read_bytes() == b"hi"
    blob_utils.delete_blob("user-uploads", "alice/a.txt", is_prefix=False)
    assert not (tmp_path / "user-uploads" / "alice" / "a.txt").exists()
