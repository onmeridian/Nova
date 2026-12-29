
import logging
from typing import Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from bson import ObjectId

from nova.api.oauth_return import finish_in_nova
from nova.storage.mongo import get_db
from nova.settings import settings
from nova.auth.dependencies import get_current_user
from nova.agents.service import get_accessible_agent
from nova.integrations.teams.oauth import complete_oauth_flow, create_oauth_flow, oauth_return_origin
from nova.integrations.teams.deployment import activate_deployment

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/teams/oauth", tags=["Teams OAuth"])


def resolve_allowed_frontend_origin(request: Request) -> Optional[str]:
    """Return the validated caller frontend origin, where the sign-in is finished."""
    raw = (request.headers.get("origin") or request.headers.get("referer") or "").strip()
    if not raw:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    candidate = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    hostname = (parsed.hostname or "").lower()
    configured_base = getattr(settings, "FRONTEND_URL", "").strip().rstrip("/")
    configured_parsed = urlsplit(configured_base) if configured_base else None
    configured_origin = (
        f"{configured_parsed.scheme}://{configured_parsed.netloc}".rstrip("/")
        if configured_parsed and configured_parsed.scheme and configured_parsed.netloc
        else None
    )
    allowed_cors = {
        item.strip().rstrip("/")
        for item in getattr(settings, "CORS_ORIGINS", [])
        if item and item.strip() != "*"
    }
    if (
        candidate == configured_origin
        or candidate in allowed_cors
        or (parsed.scheme == "http" and hostname in {"localhost", "127.0.0.1"})
    ):
        return candidate
    return None


@router.get("/login/{agent_id}")
async def microsoft_login(
    agent_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Start Microsoft OAuth for an owned custom agent."""

    try:
        agent = await get_accessible_agent(
            agent_id,
            current_user["_id"],
            include_inactive_owner=True,
        )

        if agent.get("agent_kind") != "custom":
            raise HTTPException(
                status_code=400,
                detail="Teams integration is available only for custom agents.",
            )

        authorization_url = await create_oauth_flow(
            current_user["_id"],
            agent_id,
            frontend_origin=resolve_allowed_frontend_origin(request),
        )

        return {"authorization_url": authorization_url}

    except HTTPException:
        raise
    except Exception:
        logger.exception("Could not start Microsoft OAuth")
        raise HTTPException(
            status_code=500,
            detail="Could not start Microsoft sign-in.",
        )


class TeamsOAuthCompleteRequest(BaseModel):
    state: str = Field(min_length=1, max_length=512)
    code: Optional[str] = Field(default=None, max_length=8192)
    error: Optional[str] = Field(default=None, max_length=500)


@router.get("/callback")
async def microsoft_callback(
    code: str = Query(None),
    state: str = Query(None),
    error: str = Query(None),
    error_description: str = Query(None),
):
    """Pass Microsoft's redirect to the web app; nothing is linked here."""
    if error:
        logger.warning("Microsoft OAuth returned an error: %s (%s)", error, error_description)
    origin = await oauth_return_origin(state) if state else None
    return finish_in_nova("teams", origin, state=state, code=code, error=error)


@router.post("/complete")
async def complete_microsoft_oauth(
    body: TeamsOAuthCompleteRequest,
    current_user: dict = Depends(get_current_user),
):
    """Link Microsoft to the signed-in person, who must be the one who started."""
    if body.error or not body.code:
        raise HTTPException(status_code=400, detail="Microsoft sign-in was cancelled or unsuccessful.")

    try:
        identity = await complete_oauth_flow(
            {"code": body.code, "state": body.state}, str(current_user["_id"])
        )

        db = get_db()

        user_id = identity["user_id"]
        agent_id = identity["agent_id"]

        agent = await get_accessible_agent(
            agent_id,
            user_id,
            include_inactive_owner=True,
        )

        if agent.get("agent_kind") != "custom":
            raise HTTPException(status_code=400, detail="Teams integration is available only for custom agents.")

        # Prevent one Microsoft identity from being linked
        # to multiple Nova accounts.
        existing_user = await db["users"].find_one({
            "microsoft_identity.oid": identity["oid"],
            "_id": {"$ne": ObjectId(user_id)},
        })

        if existing_user:
            raise HTTPException(status_code=409, detail="This Microsoft account is already linked to another Nova account.")

        # Save the Microsoft identity against the Nova user.
        user_result = await db["users"].update_one(
            {"_id": ObjectId(user_id)},
            {
                "$set": {
                    "microsoft_identity.oid": identity["oid"],
                    "microsoft_identity.tenant_id": identity["tid"],
                    "microsoft_identity.email": identity.get("email"),
                    "microsoft_identity.name": identity.get("name"),
                }
            },
        )

        if user_result.matched_count != 1:
            raise HTTPException(status_code=404, detail="Nova user not found.")

        # Activate the selected agent's Teams deployment.
        # This also handles replacement of an existing deployment
        # when the user has explicitly confirmed it.
        deployment_result = await activate_deployment(
            agent=agent,
            tenant_id=identity["tid"],
            owner_aad_object_id=identity["oid"],
            replace_existing=identity.get("replace_existing", False),
        )

        logger.info(
            "Microsoft identity linked to Nova agent %s",
            agent_id,
        )

        return {
            "status": "connected",
            "message": "Microsoft account successfully linked to Nova.",
            "agent_id": agent_id,
            "replaced_agent": deployment_result.get("replaced_agent", False),
        }

    except HTTPException as exc:
        logger.warning("HTTPException in Microsoft OAuth callback: %s", exc.detail)
        raise
    except ValueError as exc:
        logger.warning("ValueError in Microsoft OAuth callback: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Microsoft OAuth callback failed: %s", exc)
        raise HTTPException(status_code=500, detail="Microsoft account linking failed. Please try again.") from exc
