"""Service layer for independent, versioned Artifacts with strict backend permissions."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from nova.artifacts.schemas import (
    ArtifactCreateRequest,
    ArtifactMode,
    ArtifactOwnerType,
    ArtifactResponse,
    ArtifactShareRequest,
    ArtifactType,
    ArtifactUpdateRequest,
    ArtifactVersionResponse,
)
from nova.observability.logger import get_logger
from nova.storage.indexes import ensure_index
from nova.storage.mongo import get_db
from nova.storage.sorting import newest_first

logger = get_logger(__name__)

ARTIFACTS_COLLECTION = "artifacts"
ARTIFACT_VERSIONS_COLLECTION = "artifact_versions"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None:
        return ""
    return str(value)


def _artifacts_collection():
    db = get_db()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        )
    return db[ARTIFACTS_COLLECTION]


def _versions_collection():
    db = get_db()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        )
    return db[ARTIFACT_VERSIONS_COLLECTION]


async def ensure_artifact_indexes() -> None:
    """Create indexes for independent artifact storage and version history."""
    try:
        artifacts = _artifacts_collection()
        versions = _versions_collection()

        await ensure_index(artifacts, "artifact_id", unique=True, name="uq_artifacts_artifact_id")
        await ensure_index(artifacts, "share_token", unique=True, name="uq_artifacts_share_token")
        await ensure_index(
            artifacts,
            [("manager_user_id", 1), ("updated_at", -1)],
            name="ix_artifacts_manager_updated",
        )
        await ensure_index(
            artifacts,
            [("owner_type", 1), ("owner_id", 1)],
            name="ix_artifacts_owner",
        )
        await ensure_index(
            artifacts,
            [("status", 1), ("updated_at", -1)],
            name="ix_artifacts_status_updated",
        )

        await ensure_index(
            versions,
            [("artifact_id", 1), ("version", 1)],
            unique=True,
            name="uq_artifact_versions_artifact_version",
        )
        await ensure_index(
            versions,
            [("artifact_id", 1), ("created_at", -1)],
            name="ix_artifact_versions_artifact_created",
        )
        logger.info("Artifact and artifact version indexes initialized successfully")
    except Exception as exc:
        logger.error(f"Failed to initialize artifact indexes: {exc}", exc_info=True)


def is_artifact_manager(doc: dict[str, Any], user_id: Optional[str]) -> bool:
    """Return True if user_id owns/manages the artifact (directly or via agent ownership)."""
    if not user_id:
        return False
    return str(doc.get("manager_user_id") or "") == str(user_id)


def _normalize_email(email: Optional[str]) -> str:
    return str(email or "").strip().lower()


def _is_shared_with(doc: dict[str, Any], email: Optional[str]) -> bool:
    """True when the owner listed this email under "Shared with"."""
    normalized = _normalize_email(email)
    return bool(normalized) and normalized in (doc.get("shared_with") or [])


def _can_user_view(
    doc: dict[str, Any],
    user_id: Optional[str],
    user_email: Optional[str] = None,
    *,
    via_share_token: bool = False,
) -> bool:
    if is_artifact_manager(doc, user_id):
        return True
    if doc.get("status") != "published":
        return False
    return bool(via_share_token or (user_id and _is_shared_with(doc, user_email)))


def _can_user_edit(doc: dict[str, Any], user_id: Optional[str], user_email: Optional[str] = None) -> bool:
    if not user_id:
        return False
    if is_artifact_manager(doc, user_id):
        return True
    return (
        doc.get("status") == "published"
        and doc.get("mode") == "editable"
        and _is_shared_with(doc, user_email)
    )


def _visible_id(value: Any, viewer_user_id: Optional[str], can_manage: bool) -> str:
    """Account IDs are shown to the owner; other people only see their own."""
    text = str(value or "")
    return text if can_manage or text == str(viewer_user_id or "") else ""


def _build_urls(artifact_id: str, share_token: str, base_url: str = "") -> tuple[str, str]:
    canonical_path = f"/artifacts/{artifact_id}"
    share_path = f"/artifacts/shared/{share_token}"
    if base_url:
        root = base_url.rstrip("/")
        return f"{root}{canonical_path}", f"{root}{share_path}"
    return canonical_path, share_path


def serialize_artifact(
    doc: dict[str, Any],
    *,
    viewer_user_id: Optional[str] = None,
    viewer_email: Optional[str] = None,
    via_share_token: bool = False,
    base_url: str = "",
) -> ArtifactResponse:
    """Convert a MongoDB artifact document into an API response with computed permissions.

    Only the owner sees the recipient list and account IDs. The share link goes to the
    owner and to someone who already opened the artifact with it.
    """
    artifact_id = str(doc["artifact_id"])
    share_token = str(doc["share_token"])
    canonical_url, share_url = _build_urls(artifact_id, share_token, base_url)
    can_manage = is_artifact_manager(doc, viewer_user_id)
    can_edit = _can_user_edit(doc, viewer_user_id, viewer_email)
    show_link = can_manage or via_share_token

    def visible_id(value: Any) -> str:
        return _visible_id(value, viewer_user_id, can_manage)

    return ArtifactResponse(
        artifact_id=artifact_id,
        title=str(doc.get("title") or ""),
        artifact_type=doc.get("artifact_type") or "document",
        content=str(doc.get("content") or ""),
        language=doc.get("language"),
        mode=doc.get("mode") or "read_only",
        status=doc.get("status") or "published",
        owner_type=doc.get("owner_type") or "user",
        owner_id=visible_id(doc.get("owner_id")),
        owner_name=str(doc.get("owner_name") or ""),
        manager_user_id=visible_id(doc.get("manager_user_id")),
        share_token=share_token if show_link else "",
        share_url=share_url if show_link else "",
        canonical_url=canonical_url,
        shared_with=list(doc.get("shared_with") or []) if can_manage else [],
        current_version=int(doc.get("current_version") or 1),
        source_chat_id=doc.get("source_chat_id"),
        source_agent_id=doc.get("source_agent_id"),
        source_thread_id=doc.get("source_thread_id"),
        can_edit=can_edit,
        can_manage=can_manage,
        last_edited_by_type=doc.get("last_edited_by_type") or doc.get("owner_type") or "user",
        last_edited_by_id=visible_id(doc.get("last_edited_by_id") or doc.get("owner_id")),
        last_edited_by_name=str(doc.get("last_edited_by_name") or doc.get("owner_name") or ""),
        created_at=_serialize_datetime(doc.get("created_at")),
        updated_at=_serialize_datetime(doc.get("updated_at")),
        unpublished_at=_serialize_datetime(doc.get("unpublished_at")) or None,
    )


def serialize_version(
    doc: dict[str, Any], *, viewer_user_id: Optional[str], can_manage: bool
) -> ArtifactVersionResponse:
    """Convert a MongoDB artifact version document into an API response."""
    return ArtifactVersionResponse(
        artifact_id=str(doc["artifact_id"]),
        version=int(doc["version"]),
        title=str(doc.get("title") or ""),
        artifact_type=doc.get("artifact_type") or "document",
        content=str(doc.get("content") or ""),
        language=doc.get("language"),
        edited_by_type=doc.get("edited_by_type") or "user",
        edited_by_id=_visible_id(doc.get("edited_by_id"), viewer_user_id, can_manage),
        edited_by_name=str(doc.get("edited_by_name") or ""),
        change_note=str(doc.get("change_note") or ""),
        created_at=_serialize_datetime(doc.get("created_at")),
    )


async def _find_artifact_or_404(artifact_id: str) -> dict[str, Any]:
    doc = await _artifacts_collection().find_one({"artifact_id": artifact_id})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found",
        )
    return doc


def _require_manager(doc: dict[str, Any], user_id: str, action: str) -> None:
    if not is_artifact_manager(doc, user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only the owner can {action} this artifact",
        )


async def create_artifact(
    payload: ArtifactCreateRequest,
    *,
    owner_type: ArtifactOwnerType,
    owner_id: str,
    owner_name: str,
    manager_user_id: str,
    base_url: str = "",
) -> ArtifactResponse:
    """Create and publish an independent artifact with initial version 1."""
    now = _utcnow()
    artifact_id = f"art_{secrets.token_urlsafe(12)}"
    share_token = f"sh_{secrets.token_urlsafe(24)}"
    resolved_owner_name = (owner_name or owner_id or "Unknown").strip()
    initial_note = (payload.change_note or "Initial publish").strip() or "Initial publish"

    artifact_doc: dict[str, Any] = {
        "artifact_id": artifact_id,
        "title": payload.title,
        "artifact_type": payload.artifact_type,
        "content": payload.content,
        "language": payload.language,
        "mode": payload.mode,
        "status": "published",
        "owner_type": owner_type,
        "owner_id": str(owner_id),
        "owner_name": resolved_owner_name,
        "manager_user_id": str(manager_user_id),
        "share_token": share_token,
        "shared_with": [],
        "current_version": 1,
        # Informational references only — never cascaded on chat or agent deletion.
        "source_chat_id": payload.source_chat_id,
        "source_agent_id": payload.source_agent_id or (str(owner_id) if owner_type == "agent" else None),
        "source_thread_id": payload.source_thread_id,
        "last_edited_by_type": owner_type,
        "last_edited_by_id": str(owner_id),
        "last_edited_by_name": resolved_owner_name,
        "created_at": now,
        "updated_at": now,
        "unpublished_at": None,
    }

    version_doc: dict[str, Any] = {
        "artifact_id": artifact_id,
        "version": 1,
        "title": payload.title,
        "artifact_type": payload.artifact_type,
        "content": payload.content,
        "language": payload.language,
        "edited_by_type": owner_type,
        "edited_by_id": str(owner_id),
        "edited_by_name": resolved_owner_name,
        "change_note": initial_note,
        "created_at": now,
    }

    try:
        await _artifacts_collection().insert_one(artifact_doc)
        await _versions_collection().insert_one(version_doc)
    except PyMongoError as exc:
        logger.error(f"Failed to create artifact: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save artifact",
        ) from exc

    return serialize_artifact(artifact_doc, viewer_user_id=manager_user_id, base_url=base_url)


async def list_artifacts_for_user(
    user_id: str,
    *,
    user_email: Optional[str] = None,
    scope: str = "mine",
    artifact_type: Optional[ArtifactType] = None,
    base_url: str = "",
) -> list[ArtifactResponse]:
    """List artifacts owned/managed by the user, shared with them by others, or both."""
    uid = str(user_id)
    email = _normalize_email(user_email)
    # MongoDB matches a plain value against each item of the shared_with list.
    shared_with_me = {"status": "published", "shared_with": email}
    if scope == "shared":
        if not email:
            return []
        query: dict[str, Any] = {**shared_with_me, "manager_user_id": {"$ne": uid}}
    elif scope == "all" and email:
        query = {"$or": [{"manager_user_id": uid}, shared_with_me]}
    else:
        query = {"manager_user_id": uid}

    if artifact_type:
        query = {"$and": [query, {"artifact_type": artifact_type}]}

    docs = await newest_first(lambda: _artifacts_collection().find(query), "updated_at", 200)
    return [
        serialize_artifact(doc, viewer_user_id=uid, viewer_email=email, base_url=base_url)
        for doc in docs
    ]


async def get_artifact(
    artifact_id: str,
    user_id: str,
    *,
    user_email: Optional[str] = None,
    base_url: str = "",
) -> ArtifactResponse:
    """Fetch an artifact by ID, for its owner or someone a published one is shared with."""
    doc = await _find_artifact_or_404(artifact_id)
    if not _can_user_view(doc, user_id, user_email):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found",
        )
    return serialize_artifact(
        doc, viewer_user_id=user_id, viewer_email=user_email, base_url=base_url
    )


async def get_artifact_by_share_token(
    share_token: str,
    viewer_user_id: Optional[str] = None,
    *,
    viewer_email: Optional[str] = None,
    base_url: str = "",
) -> ArtifactResponse:
    """Fetch a published artifact via its independent share link."""
    doc = await _artifacts_collection().find_one({"share_token": share_token})
    if not doc or not _can_user_view(doc, viewer_user_id, via_share_token=True):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found or no longer published",
        )
    return serialize_artifact(
        doc,
        viewer_user_id=viewer_user_id,
        viewer_email=viewer_email,
        via_share_token=True,
        base_url=base_url,
    )


async def update_artifact(
    artifact_id: str,
    payload: ArtifactUpdateRequest,
    *,
    editor_type: ArtifactOwnerType,
    editor_id: str,
    editor_name: str,
    actor_user_id: str,
    actor_email: Optional[str] = None,
    base_url: str = "",
) -> ArtifactResponse:
    """Edit an artifact and append a new version snapshot without altering ownership."""
    doc = await _find_artifact_or_404(artifact_id)
    if not _can_user_view(doc, actor_user_id, actor_email):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found",
        )
    if not _can_user_edit(doc, actor_user_id, actor_email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This artifact is read-only. Only the owner can edit it.",
        )

    updates: dict[str, Any] = {}
    if payload.title is not None:
        updates["title"] = payload.title
    if payload.content is not None:
        updates["content"] = payload.content
    if payload.artifact_type is not None:
        updates["artifact_type"] = payload.artifact_type
    if payload.language is not None:
        updates["language"] = payload.language

    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No editable fields provided",
        )

    now = _utcnow()
    resolved_editor_name = (editor_name or editor_id or "Unknown").strip()
    # Explicitly never update owner_type, owner_id, owner_name, or manager_user_id.
    updates.update({
        "last_edited_by_type": editor_type,
        "last_edited_by_id": str(editor_id),
        "last_edited_by_name": resolved_editor_name,
        "updated_at": now,
    })

    try:
        updated = await _artifacts_collection().find_one_and_update(
            {"artifact_id": artifact_id},
            {"$set": updates, "$inc": {"current_version": 1}},
            return_document=ReturnDocument.AFTER,
        )
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Artifact not found",
            )

        version_doc: dict[str, Any] = {
            "artifact_id": artifact_id,
            "version": int(updated["current_version"]),
            "title": updated["title"],
            "artifact_type": updated["artifact_type"],
            "content": updated["content"],
            "language": updated.get("language"),
            "edited_by_type": editor_type,
            "edited_by_id": str(editor_id),
            "edited_by_name": resolved_editor_name,
            "change_note": (payload.change_note or f"Edited by {resolved_editor_name}").strip(),
            "created_at": now,
        }
        await _versions_collection().insert_one(version_doc)
    except HTTPException:
        raise
    except PyMongoError as exc:
        logger.error(f"Failed to update artifact {artifact_id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save artifact update",
        ) from exc

    return serialize_artifact(
        updated, viewer_user_id=actor_user_id, viewer_email=actor_email, base_url=base_url
    )


async def change_artifact_mode(
    artifact_id: str,
    mode: ArtifactMode,
    user_id: str,
    *,
    base_url: str = "",
) -> ArtifactResponse:
    """Owner/manager only: change publish mode between editable and read_only."""
    doc = await _find_artifact_or_404(artifact_id)
    _require_manager(doc, user_id, "change the mode of")

    now = _utcnow()
    updated = await _artifacts_collection().find_one_and_update(
        {"artifact_id": artifact_id},
        {"$set": {"mode": mode, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    return serialize_artifact(updated, viewer_user_id=user_id, base_url=base_url)


async def share_artifact(
    artifact_id: str,
    payload: ArtifactShareRequest,
    user_id: str,
    *,
    base_url: str = "",
) -> ArtifactResponse:
    """Owner/manager only: ensure published, manage shared recipients, or rotate share link."""
    doc = await _find_artifact_or_404(artifact_id)
    _require_manager(doc, user_id, "share")

    now = _utcnow()
    updates: dict[str, Any] = {
        "status": "published",
        "unpublished_at": None,
        "updated_at": now,
    }
    if payload.shared_with is not None:
        updates["shared_with"] = payload.shared_with
    if payload.rotate_token:
        updates["share_token"] = f"sh_{secrets.token_urlsafe(24)}"

    updated = await _artifacts_collection().find_one_and_update(
        {"artifact_id": artifact_id},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    return serialize_artifact(updated, viewer_user_id=user_id, base_url=base_url)


async def publish_artifact(
    artifact_id: str,
    user_id: str,
    *,
    base_url: str = "",
) -> ArtifactResponse:
    """Owner/manager only: re-publish an unpublished artifact."""
    doc = await _find_artifact_or_404(artifact_id)
    _require_manager(doc, user_id, "publish")

    now = _utcnow()
    updated = await _artifacts_collection().find_one_and_update(
        {"artifact_id": artifact_id},
        {"$set": {"status": "published", "unpublished_at": None, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    return serialize_artifact(updated, viewer_user_id=user_id, base_url=base_url)


async def unpublish_artifact(
    artifact_id: str,
    user_id: str,
    *,
    base_url: str = "",
) -> ArtifactResponse:
    """Owner/manager only: unpublish an artifact so others can no longer view or edit it."""
    doc = await _find_artifact_or_404(artifact_id)
    _require_manager(doc, user_id, "unpublish")

    now = _utcnow()
    updated = await _artifacts_collection().find_one_and_update(
        {"artifact_id": artifact_id},
        {"$set": {"status": "unpublished", "unpublished_at": now, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    return serialize_artifact(updated, viewer_user_id=user_id, base_url=base_url)


async def delete_artifact(artifact_id: str, user_id: str) -> None:
    """Owner/manager only: permanently delete an artifact and its version history."""
    doc = await _find_artifact_or_404(artifact_id)
    _require_manager(doc, user_id, "delete")

    await _versions_collection().delete_many({"artifact_id": artifact_id})
    await _artifacts_collection().delete_one({"artifact_id": artifact_id})


async def list_artifact_versions(
    artifact_id: str, user_id: str, user_email: Optional[str] = None
) -> list[ArtifactVersionResponse]:
    """Return version history (newest first) for any viewer allowed to see the artifact."""
    doc = await _find_artifact_or_404(artifact_id)
    if not _can_user_view(doc, user_id, user_email):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found",
        )
    docs = await newest_first(lambda: _versions_collection().find({"artifact_id": artifact_id}), "version", 500)
    can_manage = is_artifact_manager(doc, user_id)
    return [serialize_version(v, viewer_user_id=user_id, can_manage=can_manage) for v in docs]


async def get_artifact_version(
    artifact_id: str,
    version: int,
    user_id: str,
    user_email: Optional[str] = None,
) -> ArtifactVersionResponse:
    """Fetch a specific historical version snapshot."""
    doc = await _find_artifact_or_404(artifact_id)
    if not _can_user_view(doc, user_id, user_email):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found",
        )
    ver = await _versions_collection().find_one({"artifact_id": artifact_id, "version": version})
    if not ver:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact version not found",
        )
    return serialize_version(
        ver, viewer_user_id=user_id, can_manage=is_artifact_manager(doc, user_id)
    )
