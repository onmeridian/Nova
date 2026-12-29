"""HTTP routes for independent, versioned, permission-enforced Artifacts."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.requests import HTTPConnection

from nova.agents.service import get_accessible_agent
from nova.artifacts.schemas import (
    ArtifactCreateRequest,
    ArtifactModeUpdateRequest,
    ArtifactResponse,
    ArtifactShareRequest,
    ArtifactType,
    ArtifactUpdateRequest,
    ArtifactVersionResponse,
)
from nova.artifacts.service import (
    change_artifact_mode,
    create_artifact,
    delete_artifact,
    get_artifact,
    get_artifact_by_share_token,
    get_artifact_version,
    list_artifact_versions,
    list_artifacts_for_user,
    publish_artifact,
    share_artifact,
    unpublish_artifact,
    update_artifact,
)
from nova.auth.dependencies import get_current_user

router = APIRouter(tags=["Artifacts"])

_optional_bearer = HTTPBearer(auto_error=False)


def _extract_base_url(request: Request) -> str:
    """Resolve public host base URL respecting reverse proxy headers."""
    forwarded_proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    forwarded_host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if forwarded_host:
        return f"{forwarded_proto}://{forwarded_host}"
    return str(request.base_url).rstrip("/")


def _user_display_name(user: dict) -> str:
    return str(user.get("name") or user.get("username") or user.get("email") or user["_id"])


def _resolve_agent_manager_id(agent: dict, actor_user_id: str) -> str:
    if agent.get("agent_kind") == "custom" and agent.get("user_id"):
        return str(agent["user_id"])
    if agent.get("managed_by") == "registry" and agent.get("created_by"):
        return str(agent["created_by"])
    return str(actor_user_id)


async def _get_optional_user(
    request: HTTPConnection,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_optional_bearer),
) -> Optional[dict]:
    if not credentials:
        return None
    try:
        return await get_current_user(request, credentials)
    except HTTPException:
        return None


# ── User-created & shared artifact routes ─────────────────────────────────

@router.post(
    "/api/artifacts",
    response_model=ArtifactResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_user_artifact(
    body: ArtifactCreateRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Create and publish an artifact owned by the authenticated user."""
    user_id = str(current_user["_id"])
    return await create_artifact(
        body,
        owner_type="user",
        owner_id=user_id,
        owner_name=_user_display_name(current_user),
        manager_user_id=user_id,
        base_url=_extract_base_url(request),
    )


@router.get(
    "/api/artifacts",
    response_model=list[ArtifactResponse],
)
async def list_artifacts(
    request: Request,
    scope: Literal["mine", "shared", "all"] = Query(default="mine"),
    artifact_type: Optional[ArtifactType] = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    """List artifacts managed by the user, shared with them, or both."""
    return await list_artifacts_for_user(
        str(current_user["_id"]),
        user_email=current_user.get("email"),
        scope=scope,
        artifact_type=artifact_type,
        base_url=_extract_base_url(request),
    )


# Static /shared/{token} route MUST be registered before /{artifact_id}
@router.get(
    "/api/artifacts/shared/{share_token}",
    response_model=ArtifactResponse,
)
async def get_shared_artifact(
    share_token: str,
    request: Request,
    current_user: Optional[dict] = Depends(_get_optional_user),
):
    """Open a published artifact via its independent share link."""
    viewer_id = str(current_user["_id"]) if current_user else None
    return await get_artifact_by_share_token(
        share_token,
        viewer_user_id=viewer_id,
        viewer_email=current_user.get("email") if current_user else None,
        base_url=_extract_base_url(request),
    )


@router.get(
    "/api/artifacts/{artifact_id}",
    response_model=ArtifactResponse,
)
async def get_artifact_detail(
    artifact_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Fetch an artifact by ID, for its owner or someone a published one is shared with."""
    return await get_artifact(
        artifact_id,
        str(current_user["_id"]),
        user_email=current_user.get("email"),
        base_url=_extract_base_url(request),
    )


@router.patch(
    "/api/artifacts/{artifact_id}",
    response_model=ArtifactResponse,
)
async def edit_artifact(
    artifact_id: str,
    body: ArtifactUpdateRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Edit an artifact (the owner, or people it is shared with when mode is editable)."""
    user_id = str(current_user["_id"])
    return await update_artifact(
        artifact_id,
        body,
        editor_type="user",
        editor_id=user_id,
        editor_name=_user_display_name(current_user),
        actor_user_id=user_id,
        actor_email=current_user.get("email"),
        base_url=_extract_base_url(request),
    )


@router.patch(
    "/api/artifacts/{artifact_id}/mode",
    response_model=ArtifactResponse,
)
async def update_artifact_mode(
    artifact_id: str,
    body: ArtifactModeUpdateRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Owner only: toggle publish mode between editable and read_only."""
    return await change_artifact_mode(
        artifact_id,
        body.mode,
        str(current_user["_id"]),
        base_url=_extract_base_url(request),
    )


@router.post(
    "/api/artifacts/{artifact_id}/share",
    response_model=ArtifactResponse,
)
async def share_artifact_endpoint(
    artifact_id: str,
    body: ArtifactShareRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Owner only: publish/share an artifact, update recipients, or rotate its link."""
    return await share_artifact(
        artifact_id,
        body,
        str(current_user["_id"]),
        base_url=_extract_base_url(request),
    )


@router.post(
    "/api/artifacts/{artifact_id}/publish",
    response_model=ArtifactResponse,
)
async def publish_artifact_endpoint(
    artifact_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Owner only: re-publish an unpublished artifact."""
    return await publish_artifact(
        artifact_id,
        str(current_user["_id"]),
        base_url=_extract_base_url(request),
    )


@router.post(
    "/api/artifacts/{artifact_id}/unpublish",
    response_model=ArtifactResponse,
)
async def unpublish_artifact_endpoint(
    artifact_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Owner only: unpublish an artifact so others can no longer view or edit it."""
    return await unpublish_artifact(
        artifact_id,
        str(current_user["_id"]),
        base_url=_extract_base_url(request),
    )


@router.delete(
    "/api/artifacts/{artifact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_artifact_endpoint(
    artifact_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Owner only: permanently delete an artifact and its version history."""
    await delete_artifact(artifact_id, str(current_user["_id"]))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/api/artifacts/{artifact_id}/versions",
    response_model=list[ArtifactVersionResponse],
)
async def get_artifact_versions_endpoint(
    artifact_id: str,
    current_user: dict = Depends(get_current_user),
):
    """List full version history (who edited and when) newest first."""
    return await list_artifact_versions(
        artifact_id, str(current_user["_id"]), current_user.get("email")
    )


@router.get(
    "/api/artifacts/{artifact_id}/versions/{version}",
    response_model=ArtifactVersionResponse,
)
async def get_artifact_version_endpoint(
    artifact_id: str,
    version: int,
    current_user: dict = Depends(get_current_user),
):
    """Fetch a specific historical version snapshot."""
    return await get_artifact_version(
        artifact_id, version, str(current_user["_id"]), current_user.get("email")
    )


# ── Agent-created artifact routes ─────────────────────────────────────────

@router.post(
    "/api/agents/{agent_id}/artifacts",
    response_model=ArtifactResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_agent_artifact(
    agent_id: str,
    body: ArtifactCreateRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Publish an artifact owned by an agent, managed by the agent's owning user."""
    actor_user_id = str(current_user["_id"])
    agent = await get_accessible_agent(agent_id, actor_user_id, include_inactive_owner=True)
    manager_user_id = _resolve_agent_manager_id(agent, actor_user_id)
    stable_agent_id = str(agent.get("agent_id") or agent_id)
    agent_name = str(agent.get("name") or stable_agent_id)

    payload_with_agent = body.model_copy(
        update={"source_agent_id": body.source_agent_id or stable_agent_id}
    )
    return await create_artifact(
        payload_with_agent,
        owner_type="agent",
        owner_id=stable_agent_id,
        owner_name=agent_name,
        manager_user_id=manager_user_id,
        base_url=_extract_base_url(request),
    )
