"""Unit tests for Anthropic Claude LLM provider support."""

from types import SimpleNamespace
import sys
import types
import pytest

from nova.llm import base_factory, factory, settings as llm_settings


@pytest.fixture(autouse=True)
def _isolate_anthropic_env(monkeypatch):
    for key in (
        "LLM_PROVIDER",
        "LLM_FALLBACK_PROVIDER",
        "LLM_ALLOW_FALLBACK",
        "ANTHROPIC_API_KEY",
        "AZURE_ANTHROPIC_API_KEY",
        "ANTHROPIC_ENDPOINT",
        "AZURE_ANTHROPIC_ENDPOINT",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_DEPLOYMENT_NAME",
        "AZURE_ANTHROPIC_DEPLOYMENT_NAME",
        "ANTHROPIC_MODEL",
        "ANTHROPIC_TEMPERATURE",
        "ANTHROPIC_MAX_TOKENS",
    ):
        monkeypatch.delenv(key, raising=False)


def test_get_llm_provider_supports_anthropic_and_claude_alias(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert llm_settings.get_llm_provider() == "anthropic"

    monkeypatch.setenv("LLM_PROVIDER", "claude")
    assert llm_settings.get_llm_provider() == "anthropic"

    monkeypatch.setenv("LLM_FALLBACK_PROVIDER", "anthropic")
    monkeypatch.setenv("LLM_ALLOW_FALLBACK", "true")
    assert llm_settings.get_fallback_settings() == ("anthropic", True)


def test_get_anthropic_settings_requires_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        llm_settings.get_anthropic_settings()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    cfg = llm_settings.get_anthropic_settings()
    assert cfg["api_key"] == "sk-ant-test-key"
    assert cfg["model"] == "claude-opus-4-20250514"
    assert cfg["base_url"] == "https://api.anthropic.com"
    assert cfg["api_version"] == "2023-06-01"


def test_model_completion_anthropic_messages_api(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-opus-4-20250514")

    captured = {}

    class _DummyResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "content": [
                    {"type": "text", "text": '{"ok": true}'},
                ]
            }

    class _DummyClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return _DummyResponse()

    monkeypatch.setattr(llm_settings.httpx, "Client", _DummyClient)

    result = llm_settings.model_completion(
        messages=[
            {"role": "system", "content": "Be concise."},
            {"role": "user", "content": "Return JSON."},
        ],
        temperature=0.1,
        max_tokens=512,
        response_format={"type": "json_object"},
    )

    assert result.choices[0].message.content == '{"ok": true}'
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["x-api-key"] == "sk-ant-test-key"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["json"]["model"] == "claude-opus-4-20250514"
    assert captured["json"]["max_tokens"] == 512
    assert captured["json"]["messages"] == [{"role": "user", "content": "Return JSON."}]
    assert "Be concise." in captured["json"]["system"]
    assert "valid JSON" in captured["json"]["system"]


def test_base_factory_returns_chat_anthropic(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-opus-4-20250514")

    class _FakeChatAnthropic:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def with_structured_output(self, schema):
            return ("structured", self.kwargs, schema)

    fake_mod = types.ModuleType("langchain_anthropic")
    fake_mod.ChatAnthropic = _FakeChatAnthropic
    monkeypatch.setitem(sys.modules, "langchain_anthropic", fake_mod)

    llm = base_factory.get_llm_provider()
    assert isinstance(llm, _FakeChatAnthropic)
    assert llm.kwargs["model"] == "claude-opus-4-20250514"
    assert llm.kwargs["api_key"] == "sk-ant-test-key"

    structured = base_factory.get_llm_provider(structured_class="DummySchema")
    assert structured[0] == "structured"
    assert structured[2] == "DummySchema"


def test_crewai_factory_supports_anthropic(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-opus-4-20250514")

    captured = {}

    def _fake_llm(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(**kwargs)

    monkeypatch.setattr(factory, "LLM", _fake_llm)
    monkeypatch.delenv("ANTHROPIC_TEMPERATURE", raising=False)
    llm = factory._get_crewai_llm(temperature=0.2)
    assert llm.model == "anthropic/claude-opus-4-20250514"
    assert llm.api_key == "sk-ant-test-key"
    # Some Claude models reject temperature, so it is only sent when configured.
    assert "temperature" not in captured

    captured.clear()
    monkeypatch.setenv("ANTHROPIC_TEMPERATURE", "0.3")
    factory._get_crewai_llm(temperature=0.2)
    assert captured["temperature"] == 0.3


@pytest.mark.asyncio
async def test_openai_service_routes_general_chats_to_anthropic_and_ollama(monkeypatch):
    from nova.llm import openai_service

    captured = {}

    class _DummyResponse:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _DummyAsyncClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            if url.endswith("/v1/messages"):
                return _DummyResponse({
                    "content": [{"type": "text", "text": "Claude reply"}],
                    "usage": {"input_tokens": 12, "output_tokens": 8},
                })
            return _DummyResponse({
                "message": {"content": "Ollama reply"},
                "prompt_eval_count": 10,
                "eval_count": 5,
            })

    monkeypatch.setattr(openai_service.httpx, "AsyncClient", _DummyAsyncClient)

    # 1. Anthropic with multimodal image
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-opus-4-20250514")

    text, usage = await openai_service.generate_chat_completion(
        messages=[
            {"role": "system", "content": "Be helpful."},
            {"role": "user", "content": "Describe this", "images": ["data:image/png;base64,AAAA"]},
        ]
    )
    assert text == "Claude reply"
    assert usage.total_tokens == 20
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    # The token-budget instruction is appended after the caller's system prompt.
    assert captured["json"]["system"].startswith("Be helpful.\n\n")
    assert captured["json"]["messages"][0]["content"][1]["source"]["media_type"] == "image/png"
    assert captured["json"]["messages"][0]["content"][1]["source"]["data"] == "AAAA"

    # 2. Ollama
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1")
    text, usage = await openai_service.generate_chat_completion(
        messages=[{"role": "user", "content": "Hi"}]
    )
    assert text == "Ollama reply"
    assert usage.total_tokens == 15
    assert captured["url"].endswith("/api/chat")
    assert captured["json"]["model"] == "llama3.1"


def test_azure_foundry_anthropic_endpoint_and_deployment_name(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_ENDPOINT", "https://agenticainew.services.ai.azure.com/anthropic/")
    monkeypatch.setenv("ANTHROPIC_DEPLOYMENT_NAME", "claude-opus-5-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-foundry-key")

    cfg = llm_settings.get_anthropic_settings()
    assert cfg["base_url"] == "https://agenticainew.services.ai.azure.com/anthropic"
    assert cfg["model"] == "claude-opus-5-5"
    assert cfg["api_key"] == "sk-foundry-key"
