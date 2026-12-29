"""Chat with no model connected says what to do, not "Internal server error"."""

import asyncio

import pytest
from fastapi import HTTPException

from nova.api.routes.azure_ai import openai as route


def test_chat_explains_how_to_connect_a_model(monkeypatch):
    async def no_own_model(*args, **kwargs):
        return None

    async def history(messages, uid):
        return [{"role": "system", "content": ""}, {"role": "user", "content": "hi"}]

    async def ollama_down(**kwargs):
        raise RuntimeError("Local model service unavailable or returned invalid data")

    monkeypatch.setattr(route, "model_for_request", no_own_model)
    monkeypatch.setattr(route, "conversation", history)
    monkeypatch.setattr(route, "generate_chat_completion", ollama_down)
    request = route.OpenAIChatRequest(messages=[{"role": "user", "content": "hi"}])

    with pytest.raises(HTTPException) as caught:
        asyncio.run(route.chat_completion(request, {"_id": "u1"}, None))

    # 4xx, so the safe error handler passes the message on to the person
    assert caught.value.status_code == 409
    assert "Settings" in caught.value.detail and "Ollama" in caught.value.detail
