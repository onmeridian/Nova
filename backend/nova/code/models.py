"""The models a Nova Code session may use: the person's usable models that can call tools."""

from __future__ import annotations

from nova.llm import policy
from nova.llm.tool_calling import is_reasoning


def as_model_id(value: str) -> str:
    """Sessions saved before model ids hold a bare Azure deployment name."""
    value = (value or "").strip()
    if not value or value.startswith(("nova:", "own:")):
        return value
    return f"nova:azure_openai:{value}"


async def usable_models(user_id: str) -> list[dict]:
    """[{id, label, source}]"""
    return [{"id": m.id, "label": m.label, "source": m.source, "supports_images": m.supports_images, "reasoning": is_reasoning(m.provider, m.name)}
            for m in await policy.models_for(user_id) if m.supports_tools]


async def default_model(user_id: str) -> str:
    return await policy.default_model_for(user_id, "code")


def model_label(model_id: str, listed: list[dict]) -> str:
    return next((m["label"] for m in listed if m["id"] == model_id), model_id.split(":", 2)[-1])
