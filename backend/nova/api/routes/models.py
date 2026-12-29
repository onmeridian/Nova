"""Settings → Models: the models a person may use, their own connections, and the company policy."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr

from nova.auth.dependencies import get_current_user
from nova.auth.rate_limiter import RateLimiter
from nova.llm import connections, policy
from nova.llm.catalog import company_models
from nova.llm.net_guard import UnsafeEndpoint, check_public_https
from nova.llm.probe import clean_endpoint, probe

router = APIRouter(tags=["Models"])
# Testing a connection makes the server call an address the person typed: keep it slow.
test_limiter = RateLimiter(limit=20, window_seconds=60, scope="model_test")
LIMITERS = (test_limiter,)


class Prefs(BaseModel):
    hidden: Optional[list[str]] = Field(default=None, max_length=200)
    default_chat: Optional[str] = Field(default=None, max_length=300)
    default_code: Optional[str] = Field(default=None, max_length=300)


class ConnectionBody(BaseModel):
    id: Optional[str] = Field(default=None, max_length=40)
    provider: str = Field(default="", max_length=40)
    label: str = Field(default="", max_length=60)
    endpoint: str = Field(default="", max_length=500)
    api_version: str = Field(default="", max_length=40)
    models: list[str] = Field(default_factory=list, max_length=connections.MAX_MODELS)
    key: Optional[SecretStr] = None


class PolicyBody(BaseModel):
    blocked_models: Optional[list[str]] = Field(default=None, max_length=500)
    byok_enabled: Optional[bool] = None
    byok_providers: Optional[list[str]] = Field(default=None, max_length=10)


def _is_admin(user: dict) -> bool:
    roles = user.get("roles") or []
    roles = [roles] if isinstance(roles, str) else roles
    return bool(user.get("is_admin")) or "platform_admin" in {str(r).strip().lower() for r in roles}


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail="Only an admin can change company model settings.")
    return user


@router.get("/api/models")
async def my_models(user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    rules, prefs = await policy.get_policy(), await policy.get_prefs(uid)
    company = [{"id": m.id, "label": m.label, "provider": m.provider,
                "state": "blocked" if m.id in rules["blocked_models"]
                else "hidden" if m.id in prefs["hidden"] else "on"} for m in company_models()]
    return {
        "models": [{"id": m.id, "label": m.label, "provider": m.provider, "source": m.source,
                    "supports_tools": m.supports_tools, "supports_images": m.supports_images}
                   for m in await policy.models_for(uid)],
        "defaults": {s: await policy.default_model_for(uid, s) for s in ("chat", "code")},
        "company": company,
        "byok": {"enabled": rules["byok_enabled"], "providers": rules["byok_providers"]},
        "connections": [asdict(c) for c in await connections.list_connections(uid)],
        "is_admin": _is_admin(user),
    }


@router.put("/api/models/prefs")
async def save_prefs(body: Prefs, user: dict = Depends(get_current_user)):
    return await policy.set_prefs(str(user["_id"]), body.model_dump())


async def _allowed(provider: str) -> None:
    rules = await policy.get_policy()
    if not rules["byok_enabled"] or (provider in connections.PROVIDER_KINDS
                                     and provider not in rules["byok_providers"]):
        raise HTTPException(status_code=403, detail="Your admin does not allow this.")


async def _save(uid: str, connection_id: Optional[str], body: ConnectionBody):
    await _allowed(body.provider)
    try:
        conn = await connections.save_connection(
            uid, connection_id=connection_id, provider=body.provider, label=body.label, endpoint=body.endpoint,
            api_version=body.api_version, models=body.models,
            key=body.key.get_secret_value() if body.key else None)
    except KeyError:
        raise HTTPException(status_code=404, detail="Connection not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return asdict(conn)


@router.post("/api/models/connections", status_code=201)
async def add_connection(body: ConnectionBody, user: dict = Depends(get_current_user)):
    return await _save(str(user["_id"]), None, body)


@router.patch("/api/models/connections/{connection_id}")
async def change_connection(connection_id: str, body: ConnectionBody, user: dict = Depends(get_current_user)):
    return await _save(str(user["_id"]), connection_id, body)


@router.delete("/api/models/connections/{connection_id}", status_code=204)
async def remove_connection(connection_id: str, user: dict = Depends(get_current_user)):
    try:
        await connections.delete_connection(str(user["_id"]), connection_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Connection not found") from None
    return Response(status_code=204)


@router.post("/api/models/connections/test", dependencies=[Depends(test_limiter)])
async def test_connection(body: ConnectionBody, user: dict = Depends(get_current_user)):
    """Test a saved connection ({id}) or one about to be saved."""
    uid = str(user["_id"])
    key = body.key.get_secret_value().strip() if body.key else ""
    provider, endpoint, version, names = body.provider, body.endpoint, body.api_version, body.models
    if body.id:
        saved = next((c for c in await connections.list_connections(uid) if c.id == body.id), None)
        if saved is None:
            raise HTTPException(status_code=404, detail="Connection not found")
        provider, endpoint, version, names = saved.provider, saved.endpoint, saved.api_version, saved.models
        key = await connections.connection_key(uid, saved.id) or ""
    await _allowed(provider)
    if provider not in connections.PROVIDER_KINDS or not key:
        raise HTTPException(status_code=400, detail="Choose a provider and enter the key.")
    endpoint = clean_endpoint(provider, endpoint)
    if provider in connections.NEEDS_ENDPOINT or (provider == "anthropic" and endpoint):
        try:
            endpoint = await asyncio.to_thread(check_public_https, endpoint)
        except UnsafeEndpoint as exc:
            return {"ok": False, "models": [], "error": str(exc)}
    else:
        endpoint = policy.OWN_ENDPOINTS[provider]
    result = await probe(provider, endpoint, version, key, names)
    if body.id:
        await connections.record_test(uid, body.id, datetime.now(timezone.utc).isoformat(), result["ok"])
    return result


@router.get("/api/admin/models/policy")
async def read_policy(_: dict = Depends(require_admin)):
    return await policy.get_policy()


@router.put("/api/admin/models/policy")
async def write_policy(body: PolicyBody, _: dict = Depends(require_admin)):
    return await policy.set_policy(body.model_dump())
