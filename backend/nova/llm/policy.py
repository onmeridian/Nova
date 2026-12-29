"""Which models a person may use, and the credentials to call them with."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import bson

from nova.llm import connections
from nova.llm.context import current_model
from nova.llm.catalog import Model, capabilities, company_models, parse_model_id
from nova.llm.net_guard import UnsafeEndpoint, check_public_https
from nova.llm.settings import get_anthropic_settings, get_azure_openai_settings, get_ollama_settings
from nova.storage.mongo import get_db, get_users_collection

OWN_ENDPOINTS = {"openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com"}


class ModelUnavailable(RuntimeError):
    """The chosen model cannot be used; the message tells the person why."""


@dataclass(frozen=True)
class ResolvedModel:
    id: str
    label: str
    provider: str
    name: str
    source: str
    api_key: str = field(repr=False, default="")
    endpoint: str = ""
    api_version: str = ""
    supports_tools: bool = True
    supports_images: bool = False
    context_window: int = 128_000


def _settings_collection():
    db = get_db()
    return None if db is None else db["platform_settings"]


def _database_up() -> bool:
    """Nova Code also runs without a database; then nobody has preferences or connections."""
    try:
        get_users_collection()
    except TypeError:  # storage.mongo before connecting
        return False
    return True


def _default_policy() -> dict:
    return {"blocked_models": [], "byok_enabled": True, "byok_providers": list(connections.PROVIDER_KINDS)}


async def get_policy() -> dict:
    """A failed read raises: treating it as "nothing is blocked" would let blocked models run."""
    collection = _settings_collection()
    stored = None if collection is None else await collection.find_one({"_id": "models"})
    merged = _default_policy()
    merged.update({k: v for k, v in (stored or {}).items() if k in merged})
    return merged


async def set_policy(changes: dict) -> dict:
    collection = _settings_collection()
    if collection is None:
        raise RuntimeError("The database is not connected.")
    keep = {k: v for k, v in changes.items() if k in _default_policy() and v is not None}
    if keep:
        await collection.update_one({"_id": "models"}, {"$set": keep}, upsert=True)
    return await get_policy()


async def get_prefs(user_id: str) -> dict:
    prefs = {"hidden": [], "default_chat": "", "default_code": ""}
    if bson.ObjectId.is_valid(user_id or "") and _database_up():
        doc = await get_users_collection().find_one({"_id": bson.ObjectId(user_id)}) or {}
        prefs.update({k: v for k, v in (doc.get("model_prefs") or {}).items() if k in prefs})
    return prefs


async def set_prefs(user_id: str, changes: dict) -> dict:
    keep = {k: v for k, v in changes.items() if k in ("hidden", "default_chat", "default_code") and v is not None}
    if keep:
        await get_users_collection().update_one(
            {"_id": bson.ObjectId(user_id)}, {"$set": {f"model_prefs.{k}": v for k, v in keep.items()}})
    return await get_prefs(user_id)


def _own_model(conn, name: str) -> Model:
    return Model(id=f"own:{conn.id}:{name}", label=f"{name} · {conn.label}", provider=conn.provider, name=name,
                 source="own", **capabilities(conn.provider, name))


async def models_for(user_id: str) -> list[Model]:
    """Company models this person has not hidden and nobody blocked, then their own."""
    policy, prefs = await get_policy(), await get_prefs(user_id)
    off = set(policy["blocked_models"]) | set(prefs["hidden"])
    found = [m for m in company_models() if m.id not in off]
    if policy["byok_enabled"] and bson.ObjectId.is_valid(user_id or "") and _database_up():
        for conn in await connections.list_connections(user_id):
            if conn.provider in policy["byok_providers"]:
                found += [_own_model(conn, name) for name in conn.models]
    return [m for m in found if m.id not in policy["blocked_models"]]


async def default_model_for(user_id: str, surface: str = "chat") -> str:
    """The person's choice while they may still use it, else the first company model."""
    usable = [m for m in await models_for(user_id) if surface != "code" or m.supports_tools]
    chosen = (await get_prefs(user_id)).get(f"default_{surface}")
    if any(m.id == chosen for m in usable):
        return chosen
    blocked = set((await get_policy())["blocked_models"])
    fallback = usable or [m for m in company_models()
                          if m.id not in blocked and (surface != "code" or m.supports_tools)]
    return next((m.id for m in fallback if m.source == "nova"), fallback[0].id if fallback else "")


def _company_credentials(provider: str) -> tuple[str, str, str]:
    if provider == "azure_openai":
        cfg = get_azure_openai_settings(company=True)
        return cfg["api_key"], cfg["endpoint"], cfg["api_version"]
    if provider == "anthropic":
        cfg = get_anthropic_settings(company=True)
        return cfg["api_key"], cfg["base_url"], cfg["api_version"]
    return "", get_ollama_settings(company=True)["base_url"], ""


async def model_for_request(user_id: str, requested: str | None, surface: str = "chat",
                            company_only: bool = False) -> ResolvedModel | None:
    """The model for one request: the one asked for, else the person's default.

    company_only swaps a person's own model for the company default (Teams). None means Nova has no
    model catalog configured, so the call paths behave as before.
    """
    model_id = requested
    if not model_id:
        current = current_model()
        if current is not None and not (company_only and current.source == "own"):
            return current
        model_id = await default_model_for(user_id, surface)
    if company_only and (not model_id or model_id.startswith("own:")):
        blocked = set((await get_policy())["blocked_models"])
        model_id = next((m.id for m in company_models() if m.id not in blocked), "")
    if not model_id:
        if company_models():
            raise ModelUnavailable("Every model is blocked or unavailable. Ask your admin.")
        return None
    current = current_model()
    if current is not None and current.id == model_id:
        return current
    return await resolve(user_id, model_id)


async def resolve(user_id: str, model_id: str) -> ResolvedModel:
    try:
        source, middle, name = parse_model_id(model_id)
    except ValueError:
        raise ModelUnavailable("That model is not available. Choose another one.") from None
    policy = await get_policy()
    if model_id in policy["blocked_models"]:
        raise ModelUnavailable(f"{name} is blocked by your admin. Choose another model.")
    if source == "nova":
        model = next((m for m in company_models() if m.id == model_id), None)
        if model is None:
            raise ModelUnavailable(f"{name} was removed from Nova. Choose another model.")
        key, endpoint, version = _company_credentials(model.provider)
        return ResolvedModel(**model.__dict__, api_key=key, endpoint=endpoint, api_version=version)

    if not policy["byok_enabled"]:
        raise ModelUnavailable("Your admin has turned off your own models. Choose a Nova model.")
    conn = None
    if bson.ObjectId.is_valid(user_id or "") and _database_up():
        conn = next((c for c in await connections.list_connections(user_id) if c.id == middle), None)
    if conn is None or name not in conn.models:
        raise ModelUnavailable("This model was removed. Choose another one in Settings → Models.")
    if conn.provider not in policy["byok_providers"]:
        raise ModelUnavailable("Your admin does not allow this provider. Choose another model.")
    key = await connections.connection_key(user_id, conn.id)
    if not key:
        raise ModelUnavailable(f"The key for {conn.label} could not be read; enter it again in Settings → Models.")
    endpoint = conn.endpoint or OWN_ENDPOINTS.get(conn.provider, "")
    if conn.provider in connections.NEEDS_ENDPOINT or conn.endpoint:
        try:
            endpoint = await asyncio.to_thread(check_public_https, conn.endpoint)
        except UnsafeEndpoint as exc:
            raise ModelUnavailable(f"{conn.label}: {exc}") from None
    version = conn.api_version
    if not version:
        version = {"azure_openai": "2024-12-01-preview", "anthropic": "2023-06-01"}.get(conn.provider, "")
    model = _own_model(conn, name)
    return ResolvedModel(**model.__dict__, api_key=key, endpoint=endpoint, api_version=version)
