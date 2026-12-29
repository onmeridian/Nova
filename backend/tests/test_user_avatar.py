"""What people can change on their own profile: a strictly validated avatar, and their name."""

import asyncio
import base64
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from nova.api.routes import auth
from nova.auth.avatar import MAX_IMAGE_CHARS, AvatarUpdate
from nova.auth.schemas import ProfileUpdate


def photo(data: bytes, mime: str = "image/jpeg") -> dict:
    return {"kind": "image", "src": f"data:{mime};base64,{base64.b64encode(data).decode()}"}


JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


@pytest.mark.parametrize("avatar", [
    {"kind": "initials", "colors": ["#7c5cff", "#22d3ee"]},
    {"kind": "character", "id": "robot"},
    {"kind": "mutant", "seed": "k3x9a1zq"},
    photo(JPEG),
    photo(b"\x89PNG\r\n\x1a\n" + b"0" * 50, "image/png"),
    photo(b"RIFF0000WEBP" + b"0" * 50, "image/webp"),
])
def test_valid_avatars(avatar):
    assert AvatarUpdate(avatar=avatar).avatar.model_dump() == avatar


@pytest.mark.parametrize("avatar", [
    {"kind": "image", "url": "https://example.com/a.png"},
    {"kind": "initials", "colors": ["red"]},
    {"kind": "initials", "colors": ["#000000", "#111111", "#222222"]},
    {"kind": "character", "id": "<script>"},
    {"kind": "mutant", "seed": "x" * 40},
    {"kind": "mutant", "seed": "abc", "extra": 1},
    {"kind": "image", "src": "https://example.com/a.png"},
    photo(b"<svg onload=alert(1)>", "image/svg+xml"),
    photo(b"<svg onload=alert(1)>", "image/png"),
    photo(JPEG, "image/png"),
    photo(JPEG + b"0" * MAX_IMAGE_CHARS),
    {"kind": "image", "src": "data:image/jpeg;base64,abc"},
])
def test_invalid_avatars_rejected(avatar):
    with pytest.raises(ValidationError):
        AvatarUpdate(avatar=avatar)


USER = {"_id": "507f1f77bcf86cd799439011"}


class Users:
    def __init__(self, matched=1):
        self.matched = matched
        self.calls = []

    async def update_one(self, query, update):
        self.calls.append((str(query["_id"]), update))
        return SimpleNamespace(matched_count=self.matched)


def test_saves_the_trimmed_name_for_the_caller_only(monkeypatch):
    users = Users()
    monkeypatch.setattr(auth, "get_users_collection", lambda: users)
    result = asyncio.run(auth.update_me(ProfileUpdate(name="  Ada Lovelace "), USER))
    assert result == {"name": "Ada Lovelace"}
    assert users.calls == [(USER["_id"], {"$set": {"name": "Ada Lovelace"}})]


def test_missing_user_is_reported(monkeypatch):
    monkeypatch.setattr(auth, "get_users_collection", lambda: Users(matched=0))
    with pytest.raises(HTTPException) as error:
        asyncio.run(auth.update_me(ProfileUpdate(name="Ada"), USER))
    assert error.value.status_code == 404


@pytest.mark.parametrize("body", [
    {}, {"name": " a "}, {"name": "x" * 101}, {"name": "Ada\nAdmin"}, {"name": "Ada", "is_admin": True},
])
def test_rejects_bad_names_and_other_fields(body):
    with pytest.raises(ValidationError):
        ProfileUpdate(**body)
