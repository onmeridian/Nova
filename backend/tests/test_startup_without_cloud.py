"""The backend starts on a laptop with no cloud keys and no Ollama running."""

import asyncio

from nova.llm import settings as llm
from nova.prebuilt_agents.call_audit import service as call_audit


def test_missing_ollama_does_not_stop_startup(monkeypatch):
    def unreachable(*args, **kwargs):
        raise ConnectionError("connection refused")

    monkeypatch.setattr(llm, "model_completion", unreachable)
    llm.warmup_ollama_models()


def test_speech_is_not_warmed_up_without_a_key(monkeypatch):
    calls = []

    async def post(*args, **kwargs):
        calls.append(args)

    monkeypatch.setattr(call_audit, "AZURE_SPEECH_KEY", "")
    monkeypatch.setattr(call_audit.HTTP_CLIENT, "post", post)
    asyncio.run(call_audit.warmup_azure_stt())
    assert calls == []
