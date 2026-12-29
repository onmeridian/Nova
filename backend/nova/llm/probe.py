"""Does this key work, and which models can it use? Ask the provider (a typed Azure name: a one-token reply).

Only our own wording is returned: a provider's error body can echo the key.
"""

from __future__ import annotations

from typing import Optional
from urllib.parse import quote, urlsplit

import httpx

from nova.llm.providers.openai_chat import AZURE_API_VERSION, retune

TIMEOUT_SECONDS = 10
AZURE_LIST_VERSION = "2023-03-15-preview"  # the last that lists a resource's deployments with its key
NOT_CHAT = ("embedding", "whisper", "tts", "dall-e", "transcribe", "image", "realtime", "audio")
TRANSPORT: Optional[httpx.AsyncBaseTransport] = None  # tests set a MockTransport


def is_azure(endpoint: str) -> bool:
    return (urlsplit(endpoint or "").hostname or "").endswith(".azure.com")


def clean_endpoint(provider: str, endpoint: str) -> str:
    """What people paste from the portal, cut to the address calls are built on."""
    parts = urlsplit((endpoint or "").strip())
    if parts.hostname and provider == "openai_compatible":  # routers' docs often show the whole call address
        return endpoint.strip().rstrip("/").removesuffix("/chat/completions").removesuffix("/models")
    if not parts.hostname or provider not in ("azure_openai", "anthropic"):
        return (endpoint or "").strip()
    if provider == "azure_openai":
        return f"{parts.scheme}://{parts.netloc}"
    return "" if parts.hostname == "api.anthropic.com" else f"{parts.scheme}://{parts.netloc}/anthropic"


async def _deployments(client, endpoint: str, key: str):
    """(response, chat deployments as (name, model)) of the Azure resource behind this address."""
    parts = urlsplit(endpoint)
    response = await client.get(f"{parts.scheme}://{parts.netloc}/openai/deployments?api-version={AZURE_LIST_VERSION}",
                                headers={"api-key": key})
    if not response.is_success:
        return response, []
    found = [(str(d["id"]), str(d.get("model", ""))) for d in response.json().get("data", [])
             if isinstance(d, dict) and d.get("id")]
    return response, [(n, m) for n, m in found if not any(w in (m or n).lower() for w in NOT_CHAT)]


async def probe(provider: str, endpoint: str, api_version: str, key: str, models: list) -> dict:
    """{ok, models, error}; needs_name when an Azure resource will not say what it has."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, trust_env=False, transport=TRANSPORT,
                                     follow_redirects=False) as client:
            foundry = provider == "anthropic" and is_azure(endpoint)
            if not models and (provider == "azure_openai" or foundry):
                return await _detect(client, provider, endpoint, key)
            if foundry:
                response = await client.post(
                    f"{endpoint}/v1/messages",
                    headers={"x-api-key": key, "api-key": key, "anthropic-version": "2023-06-01"},
                    json={"model": models[0], "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]})
            elif provider == "azure_openai":
                url = (f"{endpoint}/openai/deployments/{quote(models[0], safe='')}/chat/completions"
                       f"?api-version={quote(api_version or AZURE_API_VERSION, safe='')}")
                payload = {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 16}
                response = await client.post(url, headers={"api-key": key}, json=payload)
                if retune(payload, response.status_code, response.text):
                    response = await client.post(url, headers={"api-key": key}, json=payload)
            elif provider == "anthropic":
                response = await client.get(f"{endpoint}/v1/models",
                                            headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
            else:
                if urlsplit(endpoint).hostname == "openrouter.ai":  # its model list is public: check the key itself
                    checked = await client.get(f"{endpoint}/key", headers={"Authorization": f"Bearer {key}"})
                    if checked.status_code in (401, 403):
                        return _failed("The provider rejected the key.")
                response = await client.get(f"{endpoint}/models", headers={"Authorization": f"Bearer {key}"})
        if response.status_code in (401, 403):
            return _failed("The provider rejected the key.")
        if not response.is_success:
            return _failed(f"The provider answered {response.status_code}. Check the endpoint and model names.")
        if provider == "azure_openai" or foundry:
            return {"ok": True, "models": list(models), "error": ""}
        found = [str(m["id"]) for m in response.json().get("data", []) if isinstance(m, dict) and m.get("id")]
        return {"ok": True, "models": found[:1000], "error": ""}
    except httpx.TimeoutException:
        return _failed("The provider did not answer in time.")
    except (httpx.HTTPError, ValueError, AttributeError, UnicodeError):
        return _failed("The provider could not be reached or sent an unexpected answer.")


async def _detect(client, provider: str, endpoint: str, key: str) -> dict:
    if provider == "anthropic":
        response = await client.get(f"{endpoint}/v1/models", headers={
            "x-api-key": key, "api-key": key, "anthropic-version": "2023-06-01"})
        if response.is_success:
            names = [str(m["id"]) for m in response.json().get("data", []) if isinstance(m, dict) and m.get("id")]
            claude = [n for n in names if "claude" in n.lower()]
            if claude:
                return {"ok": True, "models": claude[:50], "error": ""}
    response, found = await _deployments(client, endpoint, key)
    if response.status_code in (401, 403):
        return _failed("The provider rejected the key.")
    wanted = [n for n, m in found if ("claude" in (m or n).lower()) == (provider == "anthropic")]
    if wanted:
        return {"ok": True, "models": wanted[:50], "error": ""}
    return {**_failed("Azure didn't list your deployments for this key. Type the deployment name, then test."),
            "needs_name": True}


def _failed(message: str) -> dict:
    return {"ok": False, "models": [], "error": message}
