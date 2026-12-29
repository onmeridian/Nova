"""User avatar choice (shown in the Nova top bar and sidebar).

Either a small validated identifier, or a small photo the browser has already
cropped and re-encoded. Photos are checked by content, so SVG or any other
active format can never be stored. Links to images elsewhere are not accepted.
"""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

HexColour = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


# The user record is read on every request, so photos must stay small
MAX_IMAGE_CHARS = 64_000


def _matches(mime: str, data: bytes) -> bool:
    if mime == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if mime == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    return mime == "image/webp" and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InitialsAvatar(_Base):
    kind: Literal["initials"]
    colors: list[HexColour] = Field(min_length=1, max_length=2)


class CharacterAvatar(_Base):
    kind: Literal["character"]
    id: str = Field(pattern=r"^[a-z0-9-]{1,24}$")


class MutantAvatar(_Base):
    kind: Literal["mutant"]
    seed: str = Field(pattern=r"^[a-z0-9]{1,16}$")


class ImageAvatar(_Base):
    kind: Literal["image"]
    src: str = Field(max_length=MAX_IMAGE_CHARS, pattern=r"^data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$")

    @field_validator("src")
    @classmethod
    def content_matches_type(cls, value: str) -> str:
        header, encoded = value.split(",", 1)
        try:
            data = base64.b64decode(encoded, validate=True)
        except binascii.Error as exc:
            raise ValueError("Photo is not valid") from exc
        if not _matches(header[len("data:"):-len(";base64")], data):
            raise ValueError("Photo does not match its type")
        return value


Avatar = Annotated[Union[InitialsAvatar, CharacterAvatar, MutantAvatar, ImageAvatar], Field(discriminator="kind")]


class AvatarUpdate(_Base):
    avatar: Avatar
