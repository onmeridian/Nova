"""Blob storage on the local disk, used when no Azure storage string is set.

Implements only the part of the Azure client that Nova calls. Files live at
<root>/<container>/<blob name>.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError


def _inside(root: Path, name: str) -> Path:
    """The path for one blob or container name, refusing anything outside root."""
    parts = name.replace("\\", "/").split("/")
    if any(part in ("", ".", "..") or ":" in part for part in parts):
        raise ValueError(f"unsafe storage name: {name!r}")
    return root.joinpath(*parts)


@dataclass(frozen=True)
class LocalBlobItem:
    name: str
    size: int


class _Download:
    def __init__(self, data: bytes):
        self._data = data

    def readall(self) -> bytes:
        return self._data


class LocalBlobClient:
    def __init__(self, path: Path):
        self._path = path

    @property
    def url(self) -> str:
        return self._path.as_uri()

    def upload_blob(self, data, overwrite: bool = False) -> None:
        if hasattr(data, "read"):
            data = data.read()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._path.open("wb" if overwrite else "xb") as handle:
                handle.write(data)
        except FileExistsError as exc:
            raise ResourceExistsError("The file already exists.") from exc

    def download_blob(self) -> _Download:
        try:
            return _Download(self._path.read_bytes())
        except FileNotFoundError as exc:
            raise ResourceNotFoundError("The file does not exist.") from exc

    def delete_blob(self) -> None:
        try:
            self._path.unlink()
        except FileNotFoundError as exc:
            raise ResourceNotFoundError("The file does not exist.") from exc


class LocalContainerClient:
    def __init__(self, path: Path):
        self._path = path

    def get_container_properties(self) -> dict:
        if not self._path.is_dir():
            raise ResourceNotFoundError("The container does not exist.")
        return {}

    def create_container(self) -> None:
        self._path.mkdir(parents=True, exist_ok=True)

    def get_blob_client(self, name: str) -> LocalBlobClient:
        return LocalBlobClient(_inside(self._path, name))

    def upload_blob(self, name: str, data, overwrite: bool = False) -> None:
        self.get_blob_client(name).upload_blob(data, overwrite=overwrite)

    def list_blobs(self, name_starts_with: str = ""):
        for path in sorted(self._path.rglob("*")):
            if path.is_file():
                name = path.relative_to(self._path).as_posix()
                if name.startswith(name_starts_with):
                    yield LocalBlobItem(name, path.stat().st_size)


class LocalBlobService:
    def __init__(self, root: str):
        self._root = Path(root).resolve()

    def __enter__(self) -> "LocalBlobService":
        return self

    def __exit__(self, *exc) -> None:
        return None

    def get_container_client(self, container: str) -> LocalContainerClient:
        return LocalContainerClient(_inside(self._root, container))

    def get_blob_client(self, container: str, blob: str) -> LocalBlobClient:
        return self.get_container_client(container).get_blob_client(blob)
