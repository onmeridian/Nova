"""Chat completions with native tool calling, for agents that act through tools.

Works with Azure OpenAI, OpenAI, OpenAI-compatible endpoints and Anthropic. A model that cannot
call tools raises ToolCallingUnavailable, so callers can say so instead of failing part-way.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Callable, Optional

import httpx

from nova.llm.context import PROVIDER_LABELS, current_model, own_failure
from nova.llm.policy import ResolvedModel
from nova.llm.providers import anthropic_chat, openai_chat
from nova.llm.settings import company_llm_provider, get_anthropic_settings, get_azure_openai_settings

REQUEST_TIMEOUT_SECONDS = 180
SAFE_OUTPUT_TOKENS = 4096  # every model accepts this: the fallback when one refuses a larger cap
_ADAPTERS = {"azure_openai": openai_chat, "openai": openai_chat, "openai_compatible": openai_chat,
             "anthropic": anthropic_chat}


class ToolCallingUnavailable(RuntimeError):
    """The configured model provider cannot do tool calling here."""


def company_model(name: str = "", provider: str = "") -> ResolvedModel:
    """One of the server's own models; its credentials are filled in at call time."""
    provider = provider or company_llm_provider()
    return ResolvedModel(id=f"nova:{provider}:{name}", label=name, provider=provider, name=name, source="nova")


def _target(model: Optional[ResolvedModel]) -> ResolvedModel:
    model = model or current_model() or company_model()
    if model.provider not in _ADAPTERS:
        raise ToolCallingUnavailable(
            f"Nova Code's agent needs a model that can use tools, such as azure_openai, openai or anthropic "
            f"(this one is {model.provider})."
        )
    if not model.supports_tools:
        raise ToolCallingUnavailable(f"{model.label} cannot use tools. Choose another model.")
    if model.source == "nova" and not model.api_key:
        if model.provider == "anthropic":
            cfg = get_anthropic_settings(company=True)
            return replace(model, api_key=cfg["api_key"], endpoint=cfg["base_url"],
                           api_version=cfg["api_version"], name=model.name or cfg["model"])
        cfg = get_azure_openai_settings(company=True)
        return replace(model, api_key=cfg["api_key"], endpoint=cfg["endpoint"],
                       api_version=cfg["api_version"], name=model.name or cfg["deployment"])
    return model


def is_reasoning(provider: str, name: str) -> bool:
    """Takes an effort setting. Anthropic's thinking needs its blocks kept between tool calls: not offered yet."""
    return provider in ("openai", "azure_openai") and bool(re.match(r"(o\d|gpt-5)", name or ""))


EFFORTS = ("low", "medium", "high")


def _set_effort(payload: dict, model: ResolvedModel, effort: str) -> None:
    if effort in EFFORTS and is_reasoning(model.provider, model.name):
        payload["reasoning_effort"] = effort


def _filtered(exc: Exception) -> bool:
    """A content-filter refusal. Only the code is looked at, never the body's words."""
    try:
        return exc.response.json()["error"]["code"] == "content_filter"
    except Exception:  # noqa: BLE001 - no response, an unread stream or another shape
        return False


def _failure(model: ResolvedModel, exc: Exception) -> RuntimeError:
    """A message that is safe to show: never the provider's body, which can contain the key."""
    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
    if _filtered(exc):
        return RuntimeError(f"{PROVIDER_LABELS.get(model.provider, model.provider)}'s content filter blocked this "
                            "request. Rewind to before it and reword it.")
    if model.source == "own" and not isinstance(exc, httpx.TimeoutException):
        return own_failure(model, status)
    who = PROVIDER_LABELS.get(model.provider, model.provider)
    if isinstance(exc, httpx.TimeoutException):
        return RuntimeError(f"{who} request timed out")
    if status:
        return RuntimeError(f"{who} request failed ({status})")
    return RuntimeError(f"{who} service unavailable or returned invalid data")


def _client(transport: Optional[httpx.AsyncBaseTransport]) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, trust_env=False, transport=transport,
                             follow_redirects=False)


_BAD_REPLY = (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError)


# The most one reply may be. A cap, not a target: an agent writing a whole file needs the room,
# and Claude's thinking counts against it too.
def _output_limit(model: ResolvedModel, stream: bool) -> int:
    if model.provider == "anthropic":
        return 64000 if stream else 16000  # a long reply that isn't streamed would time out
    return 16000


def _shrink(payload: dict, body: str) -> bool:
    """After a 400 that names the output limit: ask again for what every model accepts."""
    if "max_tokens" not in body and "max_completion_tokens" not in body:
        return False
    for name in ("max_tokens", "max_completion_tokens"):
        if payload.get(name, 0) > SAFE_OUTPUT_TOKENS:
            payload[name] = SAFE_OUTPUT_TOKENS
            return True
    return False


async def chat_with_tools(
    messages: list[dict],
    tools: list[dict],
    *,
    model: Optional[ResolvedModel] = None,
    max_tokens: Optional[int] = None,
    effort: str = "",
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> dict[str, Any]:
    """One model step. Returns {content, tool_calls, total_tokens}. model: default, the request's model."""
    target = _target(model)
    adapter = _ADAPTERS[target.provider]
    url, headers, payload = adapter.request(target, messages, tools, max_tokens or _output_limit(target, False), False)
    _set_effort(payload, target, effort)
    try:
        async with _client(transport) as client:
            response = await client.post(url, headers=headers, json=payload)
            if adapter is openai_chat and openai_chat.retune(payload, response.status_code, response.text):
                response = await client.post(url, headers=headers, json=payload)
            if response.status_code == 400 and _shrink(payload, response.text):
                response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            return adapter.parse_reply(response.json())
    except _BAD_REPLY as exc:
        raise _failure(target, exc) from None


async def chat_with_tools_stream(
    messages: list[dict],
    tools: list[dict],
    *,
    on_text: Callable[[str], None],
    model: Optional[ResolvedModel] = None,
    max_tokens: Optional[int] = None,
    effort: str = "",
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> dict[str, Any]:
    """chat_with_tools, streamed: text pieces go to on_text as they arrive.

    Returns the same {content, tool_calls, total_tokens} once the reply is complete.
    """
    target = _target(model)
    adapter = _ADAPTERS[target.provider]
    url, headers, payload = adapter.request(target, messages, tools, max_tokens or _output_limit(target, True), True)
    _set_effort(payload, target, effort)
    reply = adapter.Stream(on_text)
    try:
        async with _client(transport) as client:
            retuned = False
            while True:  # at most three tries: as asked, retuned for a reasoning model, then a smaller cap
                async with client.stream("POST", url, headers=headers, json=payload) as response:
                    if response.status_code == 400:
                        body = (await response.aread()).decode("utf-8", errors="ignore")
                        if not retuned and adapter is openai_chat and openai_chat.retune(payload, 400, body):
                            retuned = True
                            continue
                        if _shrink(payload, body):
                            continue
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if line.startswith("data:") and reply.feed(line[5:].strip()):
                            break
                break
    except _BAD_REPLY as exc:
        raise _failure(target, exc) from None
    return reply.result()


async def chat_streaming_with_fallback(messages: list[dict], tools: list[dict], *,
                                       on_text: Optional[Callable[[str], None]] = None, **kwargs) -> dict[str, Any]:
    """Stream; if streaming fails before any text was shown, ask once more without streaming."""
    sent = False

    def forward(piece: str) -> None:
        nonlocal sent
        if on_text is not None:  # summaries and digests have no one listening
            sent = True
            on_text(piece)

    try:
        return await chat_with_tools_stream(messages, tools, on_text=forward, **kwargs)
    except ToolCallingUnavailable:
        raise
    except RuntimeError:
        if sent:
            raise
        return await chat_with_tools(messages, tools, **kwargs)
