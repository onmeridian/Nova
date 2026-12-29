"""The company's models, from server configuration, under stable ids.

A model id is `nova:<provider>:<name>` (company) or `own:<connection_id>:<name>` (a user's own).
"""

from __future__ import annotations

from dataclasses import dataclass

from nova.llm.settings import (
    get_anthropic_settings,
    get_azure_openai_settings,
    company_llm_provider,
    get_ollama_settings,
)
from nova.settings import settings

PROVIDERS = ("azure_openai", "anthropic", "ollama")

# Capabilities by model name prefix (the longest match wins); anything else gets the defaults.
_DEFAULT_CAPS = {"supports_tools": True, "supports_images": False, "context_window": 128_000}
_CAPS = {
    "gpt-4o": {"supports_images": True},
    "gpt-4.1": {"supports_images": True, "context_window": 1_000_000},
    "gpt-5": {"supports_images": True, "context_window": 272_000},
    "o3": {"supports_images": True, "context_window": 200_000},
    "o4": {"supports_images": True, "context_window": 200_000},
    "claude": {"supports_images": True, "context_window": 200_000},
    "gpt-35": {"context_window": 16_000},
    "gpt-3.5": {"context_window": 16_000},
}


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    provider: str
    name: str
    source: str  # "nova" (company) or "own"
    supports_tools: bool = True
    supports_images: bool = False
    context_window: int = 128_000


def capabilities(provider: str, name: str) -> dict:
    lowered = (name or "").lower()
    match = max((p for p in _CAPS if lowered.startswith(p)), key=len, default="")
    caps = {**_DEFAULT_CAPS, **_CAPS.get(match, {})}
    if provider == "ollama":
        caps["supports_tools"] = False
    return caps


def parse_model_id(model_id: str) -> tuple[str, str, str]:
    """('nova', provider, name) or ('own', connection_id, name). Names may contain ':' (Ollama tags)."""
    parts = (model_id or "").split(":", 2)
    if len(parts) != 3 or parts[0] not in ("nova", "own") or not parts[1] or not parts[2]:
        raise ValueError(f"Unknown model id: {model_id!r}")
    return parts[0], parts[1], parts[2]


def _configured(provider: str) -> bool:
    try:
        if provider == "azure_openai":
            get_azure_openai_settings(company=True)
        elif provider == "anthropic":
            get_anthropic_settings(company=True)
        elif provider != "ollama":
            return False
    except ValueError:
        return False
    return True


def _default_name(provider: str) -> str:
    if provider == "azure_openai":
        return get_azure_openai_settings(company=True)["deployment"]
    if provider == "anthropic":
        return get_anthropic_settings(company=True)["model"]
    return get_ollama_settings(company=True)["model"]


def _entries(spec: str, default_provider: str):
    """(provider, label, name) from 'label=name' or 'provider:label=name' entries."""
    for part in (spec or "").split(","):
        label, _, name = part.strip().partition("=")
        provider, label = default_provider, label.strip()
        head, sep, rest = label.partition(":")
        if sep and head.strip().lower() in PROVIDERS:
            provider, label = head.strip().lower(), rest.strip()
        name = name.strip() or label
        if name:
            yield provider, label or name, name


def company_models() -> list[Model]:
    """The models this server can run, the LLM_PROVIDER default first."""
    main = company_llm_provider()
    wanted = []
    if _configured(main):
        name = _default_name(main)
        wanted.append((main, name, name))
    wanted += [("azure_openai", label, name) for _, label, name in _entries(settings.NOVA_CODE_MODELS, "azure_openai")]
    wanted += list(_entries(settings.NOVA_MODELS, main))

    found: dict[str, Model] = {}
    for provider, label, name in wanted:
        if not _configured(provider):
            continue
        model_id = f"nova:{provider}:{name}"
        known = found.get(model_id)
        if known is None:
            found[model_id] = Model(id=model_id, label=label, provider=provider, name=name, source="nova",
                                    **capabilities(provider, name))
        elif known.label == known.name and label != name:  # a configured label beats the bare name
            found[model_id] = Model(**{**known.__dict__, "label": label})
    return list(found.values())
