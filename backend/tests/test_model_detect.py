"""Adding your own Azure models: paste any address, and the names are found for you."""

import asyncio

import httpx

from nova.llm import probe as probe_module
from nova.llm.probe import clean_endpoint, probe


def run(monkeypatch, handler, *args):
    monkeypatch.setattr(probe_module, "TRANSPORT", httpx.MockTransport(handler))
    return asyncio.run(probe(*args))


def test_a_pasted_full_url_is_cut_to_the_address_the_provider_needs():
    full = "https://x.openai.azure.com/openai/deployments/gpt/chat/completions?api-version=1"
    assert clean_endpoint("azure_openai", full) == "https://x.openai.azure.com"
    for pasted in ("https://x.services.ai.azure.com", "https://x.services.ai.azure.com/anthropic/v1/messages",
                   "https://x.services.ai.azure.com/api/projects/p"):
        assert clean_endpoint("anthropic", pasted) == "https://x.services.ai.azure.com/anthropic"
    assert clean_endpoint("anthropic", "") == ""
    assert clean_endpoint("openai_compatible", "https://a.example/v1") == "https://a.example/v1"


def test_azure_deployments_are_found_without_typing_a_name(monkeypatch):
    def handler(request):
        assert request.url.path == "/openai/deployments"
        return httpx.Response(200, json={"data": [{"id": "my-gpt", "model": "gpt-4o"},
                                                  {"id": "vectors", "model": "text-embedding-3-small"}]})

    result = run(monkeypatch, handler, "azure_openai", "https://x.openai.azure.com", "", "k", [])
    assert result == {"ok": True, "models": ["my-gpt"], "error": ""}


def test_when_azure_will_not_list_them_it_asks_for_the_name(monkeypatch):
    result = run(monkeypatch, lambda r: httpx.Response(404), "azure_openai", "https://x.openai.azure.com", "", "k", [])
    assert not result["ok"] and result["needs_name"] and "deployment name" in result["error"]


def test_a_wrong_azure_key_says_so(monkeypatch):
    result = run(monkeypatch, lambda r: httpx.Response(401), "azure_openai", "https://x.openai.azure.com", "", "k", [])
    assert result["error"] == "The provider rejected the key." and not result.get("needs_name")


def test_claude_on_foundry_is_found_from_the_resource_deployments(monkeypatch):
    def handler(request):
        if request.url.path == "/anthropic/v1/models":
            return httpx.Response(404)
        assert request.url.path == "/openai/deployments"
        return httpx.Response(200, json={"data": [{"id": "claude-sonnet", "model": "claude-sonnet-5"},
                                                  {"id": "my-gpt", "model": "gpt-4o"}]})

    result = run(monkeypatch, handler, "anthropic", "https://x.services.ai.azure.com/anthropic", "", "k", [])
    assert result["models"] == ["claude-sonnet"]


def test_a_typed_claude_deployment_is_checked_with_a_message(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.headers.get("api-key")))
        return httpx.Response(200, json={})

    result = run(monkeypatch, handler, "anthropic", "https://x.services.ai.azure.com/anthropic", "", "k", ["c"])
    assert result == {"ok": True, "models": ["c"], "error": ""}
    assert seen == [("POST", "/anthropic/v1/messages", "k")]


def test_any_router_address_works_as_pasted():
    for pasted in ("https://r.example/api/v1/", "https://r.example/api/v1/chat/completions"):
        assert clean_endpoint("openai_compatible", pasted) == "https://r.example/api/v1"


def test_openrouters_public_model_list_does_not_hide_a_wrong_key(monkeypatch):
    def handler(request):
        if request.url.path == "/api/v1/key":
            return httpx.Response(401)
        return httpx.Response(200, json={"data": [{"id": "a/b"}]})

    result = run(monkeypatch, handler, "openai_compatible", "https://openrouter.ai/api/v1", "", "bad", [])
    assert result["error"] == "The provider rejected the key."
