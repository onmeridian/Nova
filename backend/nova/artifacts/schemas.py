"""Pydantic request and response schemas for Nova Artifacts."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

ArtifactType = Literal["document", "report", "table", "code", "page"]
ArtifactMode = Literal["editable", "read_only"]
ArtifactStatus = Literal["published", "unpublished"]
ArtifactOwnerType = Literal["user", "agent"]


def _strip_required_title(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Title cannot be empty")
    return cleaned


class ArtifactCreateRequest(BaseModel):
    """Payload to create and publish an independent artifact."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    artifact_type: ArtifactType = "document"
    content: str = Field(default="", max_length=500_000)
    mode: ArtifactMode = "read_only"
    language: Optional[str] = Field(default=None, max_length=40)
    source_chat_id: Optional[str] = Field(default=None, max_length=120)
    source_agent_id: Optional[str] = Field(default=None, max_length=120)
    source_thread_id: Optional[str] = Field(default=None, max_length=120)
    change_note: Optional[str] = Field(default="Initial publish", max_length=500)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return _strip_required_title(value)

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None


class ArtifactUpdateRequest(BaseModel):
    """Editable fields of an artifact. Ownership, mode, and status cannot be set here."""

    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    artifact_type: Optional[ArtifactType] = None
    content: Optional[str] = Field(default=None, max_length=500_000)
    language: Optional[str] = Field(default=None, max_length=40)
    change_note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _strip_required_title(value)

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None


class ArtifactModeUpdateRequest(BaseModel):
    """Owner-only payload to switch between editable and read-only mode."""

    model_config = ConfigDict(extra="forbid")

    mode: ArtifactMode


class ArtifactShareRequest(BaseModel):
    """Owner-only payload to share an artifact, update recipients, or rotate its link."""

    model_config = ConfigDict(extra="forbid")

    rotate_token: bool = False
    shared_with: Optional[list[str]] = Field(default=None, max_length=100)

    @field_validator("shared_with")
    @classmethod
    def normalize_shared_with(cls, values: Optional[list[str]]) -> Optional[list[str]]:
        if values is None:
            return None
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in values:
            cleaned = str(raw).strip().lower()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
        return normalized


class ArtifactVersionResponse(BaseModel):
    """A single immutable snapshot in an artifact's version history."""

    artifact_id: str
    version: int
    title: str
    artifact_type: ArtifactType
    content: str
    language: Optional[str] = None
    edited_by_type: ArtifactOwnerType
    edited_by_id: str
    edited_by_name: str
    change_note: str
    created_at: str


class ArtifactResponse(BaseModel):
    """Canonical API representation of an artifact."""

    artifact_id: str
    title: str
    artifact_type: ArtifactType
    content: str
    language: Optional[str] = None
    mode: ArtifactMode
    status: ArtifactStatus
    owner_type: ArtifactOwnerType
    owner_id: str
    owner_name: str
    manager_user_id: str
    share_token: str
    share_url: str
    canonical_url: str
    shared_with: list[str] = Field(default_factory=list)
    current_version: int
    source_chat_id: Optional[str] = None
    source_agent_id: Optional[str] = None
    source_thread_id: Optional[str] = None
    can_edit: bool
    can_manage: bool
    last_edited_by_type: ArtifactOwnerType
    last_edited_by_id: str
    last_edited_by_name: str
    created_at: str
    updated_at: str
    unpublished_at: Optional[str] = None
