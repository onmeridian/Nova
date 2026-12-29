"""Short internal calls (the scope check asks for 40 tokens) must still work on reasoning models."""

from nova.llm import settings as llm_settings
from nova.llm.providers.openai_chat import retune


def test_a_refused_small_budget_is_raised_so_thinking_does_not_eat_the_answer():
    payload = {"max_tokens": 40, "temperature": 0}
    assert retune(payload, 400, "Unsupported parameter: 'max_tokens'")
    assert payload == {"max_completion_tokens": 2048}


def test_a_larger_budget_is_kept():
    payload = {"max_tokens": 8192}
    assert retune(payload, 400, "max_tokens")
    assert payload == {"max_completion_tokens": 8192}


def test_azure_default_version_accepts_structured_replies():
    assert llm_settings.AZURE_API_VERSION >= "2024-08-01"


def test_openai_reasoning_models_get_room_to_answer_too(monkeypatch):
    import httpx

    from types import SimpleNamespace

    sent = []

    def answer(request):
        sent.append(__import__("json").loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    real = httpx.Client
    monkeypatch.setattr(llm_settings.httpx, "Client",
                        lambda **kwargs: real(transport=httpx.MockTransport(answer)))
    model = SimpleNamespace(name="gpt-5", provider="openai", endpoint="https://api.openai.com/v1", api_key="k")
    monkeypatch.setattr(llm_settings, "current_model", lambda: model)
    llm_settings._openai_completion(messages=[{"role": "user", "content": "hi"}], temperature=0, max_tokens=40)
    assert sent[0]["max_completion_tokens"] == 2048
