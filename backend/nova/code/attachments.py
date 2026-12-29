"""What a message can carry besides its text: files named with @ and pasted screenshots.

Files are sent as paths; the runtime reads them from the connected folder. Screenshots are uploaded
first and the conversation keeps only an image_ref; the bytes are added back just before a model call.
"""

from __future__ import annotations

import base64
import re
import secrets

from nova.paths import BACKEND_ROOT
from nova.storage import shared_files

MAX_FILES = 5
MAX_FILE_BYTES = 200 * 1024
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PATH_CHARS = 500
TURNS_WITH_IMAGES = 2
EARLIER_IMAGE = "[image shared earlier]"
LOCAL_DIR = str(BACKEND_ROOT / "outputs" / "nova_code_images")  # when shared files are off
_IMAGE_ID = re.compile(r"img_[0-9a-f]{24}")


def image_type(data: bytes) -> str | None:
    """PNG, JPEG or WebP, judged by the bytes and not the name."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _store():
    return shared_files.get_store() if shared_files.enabled() else shared_files.LocalStore(LOCAL_DIR)


def _key(user_id: str, session_id: str, image_id: str) -> str:
    return shared_files.key("codeimg", user_id, f"{session_id}-{image_id}")


def save_image(user_id: str, session_id: str, data: bytes) -> str:
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Images are limited to 5 MB each.")
    if image_type(data) is None:
        raise ValueError("Only PNG, JPEG and WebP images can be attached.")
    image_id = "img_" + secrets.token_hex(12)
    _store().put(_key(user_id, session_id, image_id), data)
    return image_id


def load_image(user_id: str, session_id: str, image_id: str) -> tuple[str, bytes] | None:
    """(media type, bytes), or None. The key holds the owner, so others never find it."""
    if not _IMAGE_ID.fullmatch(image_id or ""):
        return None
    data = _store().get(_key(user_id, session_id, image_id))
    mime = image_type(data) if data else None
    return (mime, data) if mime else None


def check_payload(payload: dict) -> tuple[list[str], list[str]]:
    """The message's file paths and image ids, or ValueError with what to tell the person."""
    files, images = payload.get("files") or [], payload.get("images") or []
    if not isinstance(files, list) or not all(isinstance(f, str) and 0 < len(f) <= MAX_PATH_CHARS for f in files):
        raise ValueError("Those file mentions can't be read.")
    if not isinstance(images, list) or not all(isinstance(i, str) and _IMAGE_ID.fullmatch(i) for i in images):
        raise ValueError("Those images can't be read.")
    files, images = list(dict.fromkeys(files)), list(dict.fromkeys(images))
    if len(files) > MAX_FILES:
        raise ValueError(f"Attach at most {MAX_FILES} files to one message.")
    if len(images) > MAX_IMAGES:
        raise ValueError(f"Attach at most {MAX_IMAGES} images to one message.")
    return files, images


def content_for(text: str, files: list[tuple[str, str]], image_ids: list[str]):
    """The user message as the model's history keeps it."""
    if files:
        text += "\n\nFiles the user attached:\n" + "\n".join(
            f'<file path="{path}">\n{body}\n</file>' for path, body in files)
    if not image_ids:
        return text
    return [{"type": "text", "text": text}, *({"type": "image_ref", "image_id": i} for i in image_ids)]


def expand_images(messages: list[dict], load, supported: bool = True) -> list[dict]:
    """A copy to send: pictures from the latest user turns, a note in place of older ones."""
    users = [n for n, m in enumerate(messages) if m.get("role") == "user"]
    recent = set(users[-TURNS_WITH_IMAGES:]) if supported else set()

    def part(piece: dict, show: bool) -> dict:
        if piece.get("type") != "image_ref":
            return piece
        found = load(piece["image_id"]) if show else None
        if not found:
            return {"type": "text", "text": EARLIER_IMAGE}
        mime, data = found
        return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}

    return [{**m, "content": [part(p, n in recent) for p in m["content"]]} if isinstance(m.get("content"), list) else m
            for n, m in enumerate(messages)]
