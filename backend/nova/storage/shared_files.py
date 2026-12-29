"""Files every backend copy must see: page text, SQL agent databases, generated outputs.

NOVA_SHARED_FILES chooses where they live:
  unset  blob when BLOB_CONNECTION_STRING is set, else off.
  off    (or empty) callers keep writing their own local folders, which a container loses at every deploy.
  local  one folder (NOVA_SHARED_DIR), e.g. two local backends sharing a directory.
  blob   the existing Blob container (BLOB_CONNECTION_STRING, CONTAINER_NAME) under nova-shared/.

Keys are built by key() from server-side ids only, so a key never leaves its user's folder.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
from typing import Optional

from azure.core.exceptions import ResourceNotFoundError

from nova.settings import settings

logger = logging.getLogger(__name__)

KINDS = ("pages", "sqldb", "outputs", "codeimg")
BLOB_PREFIX = "nova-shared/"
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _clean(value: str, limit: int) -> str:
    cleaned = _UNSAFE.sub("_", str(value or ""))
    cleaned = re.sub(r"\.{2,}", "_", cleaned).strip("._")[:limit]
    if not cleaned:
        raise ValueError("a shared file key needs a non-empty id")
    return cleaned


def key(kind: str, user_id: str, name: str) -> str:
    """The shared key for one user's file, e.g. pages/alice/f1.pages.json."""
    if kind not in KINDS:
        raise ValueError(f"unknown shared file kind: {kind}")
    return f"{kind}/{_clean(user_id, 64)}/{_clean(name, 200)}"


class LocalStore:
    """Shared files in one folder; the ETag is mtime and size."""

    def __init__(self, root: str) -> None:
        self.root = os.path.realpath(root)

    def _path(self, k: str) -> str:
        path = os.path.realpath(os.path.join(self.root, k))
        if os.path.isabs(k) or os.path.commonpath([self.root, path]) != self.root:
            raise ValueError("shared file key outside the store")
        return path

    def put(self, k: str, data: bytes) -> None:
        path = self._path(k)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)

    def get(self, k: str) -> Optional[bytes]:
        try:
            with open(self._path(k), "rb") as fh:
                return fh.read()
        except FileNotFoundError:
            return None

    def delete(self, k: str) -> None:
        try:
            os.unlink(self._path(k))
        except FileNotFoundError:
            pass

    def etag(self, k: str) -> Optional[str]:
        try:
            st = os.stat(self._path(k))
        except FileNotFoundError:
            return None
        return f"{st.st_mtime_ns}-{st.st_size}"

    def fetch_if_changed(self, k: str, local_path: str, known_etag: Optional[str]) -> Optional[str]:
        return _fetch_if_changed(self, k, local_path, known_etag)


class BlobStore:
    """Shared files in a Blob container under nova-shared/."""

    def __init__(self, container, prefix: str = BLOB_PREFIX) -> None:
        self.container = container
        self.prefix = prefix

    def _name(self, k: str) -> str:
        if k.startswith("/") or ".." in k.split("/"):
            raise ValueError("shared file key outside the store")
        return self.prefix + k

    def put(self, k: str, data: bytes) -> None:
        self.container.upload_blob(self._name(k), data, overwrite=True)

    def get(self, k: str) -> Optional[bytes]:
        try:
            return self.container.download_blob(self._name(k)).readall()
        except ResourceNotFoundError:
            return None

    def delete(self, k: str) -> None:
        try:
            self.container.delete_blob(self._name(k))
        except ResourceNotFoundError:
            pass

    def etag(self, k: str) -> Optional[str]:
        try:
            props = self.container.get_blob_client(self._name(k)).get_blob_properties()
        except ResourceNotFoundError:
            return None
        return props["etag"] if isinstance(props, dict) else props.etag

    def fetch_if_changed(self, k: str, local_path: str, known_etag: Optional[str]) -> Optional[str]:
        return _fetch_if_changed(self, k, local_path, known_etag)


def _fetch_if_changed(store, k: str, local_path: str, known_etag: Optional[str]) -> Optional[str]:
    """Download k to local_path only when its ETag differs from known_etag. Returns the current ETag."""
    current = store.etag(k)
    if current is None:
        return None
    if current == known_etag and os.path.isfile(local_path):
        return current
    data = store.get(k)
    if data is None:
        return None
    os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(local_path)), prefix=".tmp-")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(tmp, local_path)
    return current


_store = None
_store_lock = threading.Lock()


def mode() -> str:
    return (getattr(settings, "NOVA_SHARED_FILES", "") or "").strip().lower()


def enabled() -> bool:
    return mode() in ("local", "blob")


def get_store():
    global _store
    with _store_lock:
        if _store is None:
            current = mode()
            if current == "local":
                _store = LocalStore(settings.NOVA_SHARED_DIR)
            elif current == "blob":
                from nova.storage.blob_utils import CONTAINER_NAME, get_blob_service_client

                _store = BlobStore(get_blob_service_client().get_container_client(CONTAINER_NAME))
            else:
                raise RuntimeError("shared files are off (NOVA_SHARED_FILES is not set)")
        return _store


def reset_store() -> None:
    global _store
    with _store_lock:
        _store = None


def share_output(path: str) -> None:
    """Copy a generated output file to outputs/{user}/{name} so it survives this copy's restart.

    Only for a known user (never "system"), and never fails the tool that made the file.
    """
    if not enabled() or not path or not os.path.isfile(path):
        return
    from nova.observability.logger import user_id_ctx

    user = str(user_id_ctx.get() or "")
    if not user or user == "system":
        logger.info("Not sharing output %s: no signed-in user", os.path.basename(path))
        return
    try:
        with open(path, "rb") as fh:
            get_store().put(key("outputs", user, os.path.basename(path)), fh.read())
    except Exception as exc:  # noqa: BLE001 - the output exists locally; sharing is best effort
        logger.warning("Could not share output %s: %s", os.path.basename(path), exc)
