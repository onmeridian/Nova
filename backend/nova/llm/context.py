"""The model the current request (or background task) runs on. Unset: the server's configured provider."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_current: ContextVar = ContextVar("nova_model", default=None)

PROVIDER_LABELS = {"openai": "OpenAI", "azure_openai": "Azure OpenAI", "anthropic": "Anthropic",
                   "openai_compatible": "endpoint"}


class ModelCallError(RuntimeError):
    """A model call failed in a way the person can fix; the message is safe to show them."""


def current_model():
    return _current.get()


def own_model():
    """The current model if it runs on the person's own key."""
    model = _current.get()
    return model if model is not None and model.source == "own" else None


@contextmanager
def use_model(model):
    token = _current.set(model)
    try:
        yield model
    finally:
        _current.reset(token)


def own_failure(model, status: int | None = None) -> ModelCallError:
    """Our own words only: a provider's error body can contain the key."""
    who = PROVIDER_LABELS.get(model.provider, model.provider)
    if status in (401, 403):
        return ModelCallError(f"Your {who} key was rejected; check it in Settings → Models.")
    detail = f"answered {status}" if status else "could not be reached"
    return ModelCallError(f"{model.name} {detail}. Check your {who} connection in Settings → Models.")
