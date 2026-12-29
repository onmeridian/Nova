"""A user's own model connections. Keys live encrypted in the credential store, never with the connection."""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import asdict, dataclass, field

import bson

from nova.llm.net_guard import check_public_https
from nova.llm.probe import clean_endpoint
from nova.secrets.key_vault import delete_credential, get_credential, set_credential
from nova.storage.mongo import get_users_collection

PROVIDER_KINDS = ("openai", "azure_openai", "anthropic", "openai_compatible")
NEEDS_ENDPOINT = ("azure_openai", "openai_compatible")
MAX_CONNECTIONS = 20
MAX_MODELS = 50


@dataclass
class Connection:
    id: str
    provider: str
    label: str
    endpoint: str = ""
    api_version: str = ""
    models: list = field(default_factory=list)
    last_tested: str | None = None
    last_test_ok: bool | None = None
    key_hint: str = ""  # "••••" + the last four characters


def _key_name(connection_id: str) -> str:
    return f"LLM_CONNECTION_{connection_id}_KEY"


def _hint(key: str) -> str:
    return "••••" + (key[-4:] if len(key) >= 8 else "")


async def _document(user_id: str) -> dict:
    return await get_users_collection().find_one({"_id": bson.ObjectId(user_id)}) or {}


async def _write(user_id: str, update: dict) -> None:
    await get_users_collection().update_one({"_id": bson.ObjectId(user_id)}, update)


async def _import_legacy(user_id: str, doc: dict) -> dict:
    """Azure keys saved through /api/credentials become one connection, once. The old entries stay."""
    if doc.get("llm_connections_imported"):
        return doc
    old = doc.get("credentials") or {}
    if not all(old.get(n) for n in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT_NAME")):
        return doc
    endpoint, key, deployment = [await get_credential(user_id, n) for n in (
        "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT_NAME")]
    if not (endpoint and key and deployment):
        return doc
    await _write(user_id, {"$set": {"llm_connections_imported": True}})
    try:
        await save_connection(user_id, connection_id=None, provider="azure_openai", label="Azure OpenAI",
                              endpoint=endpoint, api_version="", models=[deployment], key=key)
    except ValueError:  # an endpoint that is no longer allowed is not carried over
        pass
    return await _document(user_id)


async def list_connections(user_id: str) -> list[Connection]:
    doc = await _import_legacy(user_id, await _document(user_id))
    return [Connection(**c) for c in (doc.get("llm_connections") or {}).values()]


async def save_connection(user_id: str, *, connection_id: str | None, provider: str, label: str, endpoint: str,
                          api_version: str, models: list, key: str | None) -> Connection:
    """Create (connection_id None, key required) or change a connection. KeyError: no such connection."""
    existing = (await _document(user_id)).get("llm_connections") or {}
    label = (label or "").strip()[:60]
    names = list(dict.fromkeys(m.strip() for m in models or [] if m and m.strip()))
    if provider not in PROVIDER_KINDS:
        raise ValueError("Choose OpenAI, Azure OpenAI, Anthropic or an OpenAI-compatible endpoint.")
    if not label:
        raise ValueError("Give the connection a name.")
    if not names or len(names) > MAX_MODELS or any(len(n) > 200 for n in names):
        raise ValueError("Choose at least one model.")
    endpoint = clean_endpoint(provider, endpoint)
    # Anthropic takes an address only for Claude on Azure AI Foundry
    if provider in NEEDS_ENDPOINT or (provider == "anthropic" and endpoint):
        endpoint = await asyncio.to_thread(check_public_https, endpoint)
    else:
        endpoint = ""
    if connection_id is None:
        if not key or not key.strip():
            raise ValueError("Enter the API key.")
        if len(existing) >= MAX_CONNECTIONS:
            raise ValueError(f"You can have at most {MAX_CONNECTIONS} connections.")
        connection_id = secrets.token_hex(6).upper()
        previous = {}
    else:
        previous = existing[connection_id]
        if previous["provider"] != provider or previous["endpoint"] != endpoint:
            if not key:  # a saved key must not be sent to a different place
                raise ValueError("Enter the key again when you change the provider or endpoint.")
    hint = previous.get("key_hint", "")
    if key and key.strip():
        await set_credential(user_id, _key_name(connection_id), key.strip())
        hint = _hint(key.strip())
    conn = Connection(id=connection_id, provider=provider, label=label, endpoint=endpoint,
                      api_version=(api_version or "").strip()[:40], models=names,
                      last_tested=previous.get("last_tested"), last_test_ok=previous.get("last_test_ok"),
                      key_hint=hint)
    await _write(user_id, {"$set": {f"llm_connections.{connection_id}": asdict(conn)}})
    return conn


async def record_test(user_id: str, connection_id: str, when: str, ok: bool) -> None:
    await _write(user_id, {"$set": {f"llm_connections.{connection_id}.last_tested": when,
                                    f"llm_connections.{connection_id}.last_test_ok": ok}})


async def delete_connection(user_id: str, connection_id: str) -> None:
    """KeyError: no such connection."""
    if connection_id not in ((await _document(user_id)).get("llm_connections") or {}):
        raise KeyError(connection_id)
    await _write(user_id, {"$unset": {f"llm_connections.{connection_id}": ""}})
    try:
        await delete_credential(user_id, _key_name(connection_id))
    except ValueError:  # already gone
        pass


async def connection_key(user_id: str, connection_id: str) -> str | None:
    return await get_credential(user_id, _key_name(connection_id))
