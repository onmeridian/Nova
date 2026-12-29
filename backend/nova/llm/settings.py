"""Provider-neutral LLM settings and completion boundary."""

from __future__ import annotations

import logging
import os
import threading
import httpx

from nova.llm.providers.openai_chat import AZURE_API_VERSION, REASONING_FLOOR, retune
from nova.llm.context import ModelCallError, current_model, own_failure, own_model
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_EMBEDDER = None
_EMBEDDER_LOCK = threading.Lock()


_VALID_LLM_PROVIDERS = {"ollama", "azure_openai", "anthropic"}


def _clean_env(value: Optional[str]) -> str:
    if value is None:
        return ""
    v = str(value).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
        v = v[1:-1].strip()
    return v


def _normalize_provider(provider: str) -> str:
    p = provider.strip().lower()
    if p == "claude":
        return "anthropic"
    return p


def get_llm_provider() -> str:
    """The provider to call now: the request's chosen model, else the server's."""
    model = current_model()
    return model.provider if model else company_llm_provider()


def _chosen(provider: str, company: bool):
    model = None if company else current_model()
    return model if model and model.provider == provider else None


def company_llm_provider() -> str:
    provider = _normalize_provider(_clean_env(os.getenv("LLM_PROVIDER")) or "ollama")
    if provider not in _VALID_LLM_PROVIDERS:
        raise ValueError("LLM_PROVIDER must be 'ollama', 'azure_openai', or 'anthropic'")
    return provider


def get_fallback_settings() -> tuple[str, bool]:
    """Return the optional fallback provider and explicit enablement flag."""
    raw = _clean_env(os.getenv("LLM_FALLBACK_PROVIDER"))
    fallback = _normalize_provider(raw) if raw else ""
    if fallback and fallback not in _VALID_LLM_PROVIDERS:
        raise ValueError("LLM_FALLBACK_PROVIDER must be 'ollama', 'azure_openai', or 'anthropic'")
    enabled = _clean_env(os.getenv("LLM_ALLOW_FALLBACK", "false")).lower() == "true"
    return fallback, enabled


def _normalize_anthropic_base_url(raw_url: str) -> str:
    url = (raw_url or "").strip().rstrip("/")
    for suffix in ("/v1/messages", "/v1"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
            break
    return url or "https://api.anthropic.com"


def get_anthropic_settings(company: bool = False) -> dict:
    """Return the Anthropic / Azure Foundry Claude settings required by the active provider."""
    def bounded(name: str, default: int, minimum: int, maximum: int) -> int:
        value = int(os.getenv(name, str(default)))
        if not minimum <= value <= maximum:
            raise ValueError(f"{name} must be between {minimum} and {maximum}")
        return value

    api_key = (
        _clean_env(os.getenv("ANTHROPIC_API_KEY"))
        or _clean_env(os.getenv("AZURE_ANTHROPIC_API_KEY"))
    )
    model = (
        _clean_env(os.getenv("ANTHROPIC_DEPLOYMENT_NAME"))
        or _clean_env(os.getenv("AZURE_ANTHROPIC_DEPLOYMENT_NAME"))
        or _clean_env(os.getenv("ANTHROPIC_MODEL"))
        or "claude-opus-4-20250514"
    )
    raw_base_url = (
        _clean_env(os.getenv("ANTHROPIC_ENDPOINT"))
        or _clean_env(os.getenv("AZURE_ANTHROPIC_ENDPOINT"))
        or _clean_env(os.getenv("ANTHROPIC_BASE_URL"))
        or "https://api.anthropic.com"
    )
    base_url = _normalize_anthropic_base_url(raw_base_url)
    api_version = _clean_env(os.getenv("ANTHROPIC_API_VERSION")) or "2023-06-01"
    chosen = _chosen("anthropic", company)
    if chosen:
        api_key, model, base_url = chosen.api_key, chosen.name, chosen.endpoint.rstrip("/")
        api_version = chosen.api_version or api_version
    if not api_key:
        raise ValueError(
            "ANTHROPIC_API_KEY (or AZURE_ANTHROPIC_API_KEY) is required when LLM_PROVIDER=anthropic"
        )
    return {
        "api_key": api_key,
        "model": model,
        "base_url": base_url,
        "api_version": api_version,
        "max_tokens": bounded("ANTHROPIC_MAX_TOKENS", 8192, 128, 64000),
        "timeout": bounded("ANTHROPIC_TIMEOUT_SECONDS", 300, 1, 1800),
    }


def get_azure_openai_settings(company: bool = False) -> dict:
    """Return the Azure OpenAI settings required by the active provider."""
    chosen = _chosen("azure_openai", company)
    if chosen:
        return {"endpoint": chosen.endpoint.rstrip("/"), "deployment": chosen.name,
                "api_key": chosen.api_key, "api_version": chosen.api_version or AZURE_API_VERSION}
    endpoint = _clean_env(os.getenv("AZURE_OPENAI_ENDPOINT")).rstrip("/")
    deployment = _clean_env(os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME"))
    api_key = _clean_env(os.getenv("AZURE_OPENAI_API_KEY"))
    api_version = _clean_env(os.getenv("AZURE_OPENAI_API_VERSION")) or AZURE_API_VERSION
    if not endpoint or not deployment or not api_key:
        raise ValueError(
            "AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT_NAME, and "
            "AZURE_OPENAI_API_KEY are required when LLM_PROVIDER=azure_openai"
        )
    return {
        "endpoint": endpoint,
        "deployment": deployment,
        "api_key": api_key,
        "api_version": api_version,
    }


def get_ollama_settings(company: bool = False) -> dict:
    """Return bounded local inference settings without cloud fallback."""
    def bounded(name: str, default: int, minimum: int, maximum: int) -> int:
        value = int(os.getenv(name, str(default)))
        if not minimum <= value <= maximum:
            raise ValueError(f"{name} must be between {minimum} and {maximum}")
        return value

    return {
        "model": getattr(_chosen("ollama", company), "name", None)
        or _clean_env(os.getenv("OLLAMA_MODEL")) or "llama3.1",
        "base_url": (os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/"),
        "num_ctx": bounded("OLLAMA_NUM_CTX", 8192, 1024, 131072),
        "num_predict": bounded("OLLAMA_NUM_PREDICT", 2048, 128, 16384),
        "timeout": bounded("OLLAMA_TIMEOUT_SECONDS", 180, 1, 1800),
    }


def _model_completion_once(provider: str, *, messages, temperature: float = 0,
                           max_tokens: int = 2048, **kwargs):
    """Call one provider once; the public wrapper owns fallback decisions."""
    if provider in ("openai", "openai_compatible"):
        return _openai_completion(messages=messages, temperature=temperature, max_tokens=max_tokens, **kwargs)

    if provider == "azure_openai":
        response_format = kwargs.pop("response_format", None)
        if kwargs:
            raise ValueError("Unsupported Azure OpenAI completion options")
        cfg = get_azure_openai_settings()
        payload = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format
        url = (
            f"{cfg['endpoint']}/openai/deployments/{cfg['deployment']}"
            f"/chat/completions?api-version={cfg['api_version']}"
        )
        try:
            with httpx.Client(timeout=get_ollama_settings()["timeout"], trust_env=False) as client:
                response = client.post(
                    url,
                    headers={"api-key": cfg["api_key"], "Content-Type": "application/json"},
                    json=payload,
                )
                if retune(payload, response.status_code, response.text):
                    response = client.post(url, headers={"api-key": cfg["api_key"]}, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException:
            raise RuntimeError("Azure OpenAI request timed out") from None
        except httpx.HTTPStatusError as exc:
            if own_model():
                raise own_failure(own_model(), exc.response.status_code) from None
            raise RuntimeError(f"Azure OpenAI request failed ({exc.response.status_code})") from None
        except (httpx.RequestError, ValueError):
            raise RuntimeError("Azure OpenAI service unavailable or returned invalid data") from None
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise RuntimeError("Azure OpenAI returned invalid data") from None
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Azure OpenAI returned an empty response")
        from types import SimpleNamespace
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    if provider == "anthropic":
        response_format = kwargs.pop("response_format", None)
        if kwargs:
            raise ValueError("Unsupported Anthropic completion options")
        cfg = get_anthropic_settings()
        system_parts: list[str] = []
        raw_chat_messages: list[dict] = []
        for msg in messages or []:
            role = str(msg.get("role", "user")).strip().lower()
            content = msg.get("content", "")
            if role == "system":
                if isinstance(content, str) and content.strip():
                    system_parts.append(content.strip())
            elif isinstance(content, str) and content.strip():
                anthropic_role = "assistant" if role == "assistant" else "user"
                raw_chat_messages.append({"role": anthropic_role, "content": content})
            elif not isinstance(content, str) and content:
                anthropic_role = "assistant" if role == "assistant" else "user"
                raw_chat_messages.append({"role": anthropic_role, "content": content})

        chat_messages: list[dict] = []
        for msg in raw_chat_messages:
            if chat_messages and chat_messages[-1]["role"] == msg["role"] and isinstance(chat_messages[-1]["content"], str) and isinstance(msg["content"], str):
                chat_messages[-1]["content"] = f"{chat_messages[-1]['content']}\n\n{msg['content']}"
            else:
                chat_messages.append(msg)
        if chat_messages and chat_messages[0]["role"] == "assistant":
            chat_messages.insert(0, {"role": "user", "content": "Continue."})
        if response_format:
            json_instruction = (
                "Respond ONLY with valid JSON. Do not wrap the response in markdown "
                "fences or include any explanation outside the JSON."
            )
            if response_format.get("type") == "json_schema" and response_format.get("json_schema"):
                json_instruction += f"\nSchema: {response_format['json_schema'].get('schema', '')}"
            system_parts.append(json_instruction)
        if not chat_messages:
            chat_messages = [{"role": "user", "content": "\n\n".join(system_parts) or "Hello"}]
            system_parts = []
        payload: dict = {
            "model": cfg["model"],
            "messages": chat_messages,
            "max_tokens": min(int(max_tokens), cfg["max_tokens"]),
        }
        raw_temp = _clean_env(os.getenv("ANTHROPIC_TEMPERATURE"))
        if raw_temp:
            payload["temperature"] = float(raw_temp)
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        url = f"{cfg['base_url']}/v1/messages"
        headers = {
            "x-api-key": cfg["api_key"],
            "api-key": cfg["api_key"],
            "anthropic-version": cfg["api_version"],
            "content-type": "application/json",
        }
        try:
            with httpx.Client(timeout=cfg["timeout"], trust_env=False) as client:
                response = client.post(url, headers=headers, json=payload)
                if response.status_code == 400 and "temperature" in payload and "temperature" in response.text.lower():
                    payload.pop("temperature", None)
                    response = client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException:
            raise RuntimeError("Anthropic request timed out") from None
        except httpx.HTTPStatusError as exc:
            if own_model():
                raise own_failure(own_model(), exc.response.status_code) from None
            body = ""
            try:
                body = exc.response.text[:500]
            except Exception:
                pass
            logger.error("Anthropic HTTP %s from %s: %s", exc.response.status_code, url, body)
            raise RuntimeError(f"Anthropic request failed ({exc.response.status_code}): {body}") from None
        except (httpx.RequestError, ValueError):
            raise RuntimeError("Anthropic service unavailable or returned invalid data") from None
        blocks = data.get("content") if isinstance(data, dict) else None
        if not isinstance(blocks, list):
            raise RuntimeError("Anthropic returned invalid data")
        content = "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Anthropic returned an empty response")
        from types import SimpleNamespace
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    from types import SimpleNamespace
    cfg = get_ollama_settings()
    response_format = kwargs.pop("response_format", None)
    if kwargs:
        raise ValueError("Unsupported local completion options")
    payload = {
        "model": cfg["model"], "messages": messages, "stream": False,
        "think": False, "keep_alive": "5m",
        "options": {"temperature": temperature, "num_ctx": cfg["num_ctx"],
                    "num_predict": min(max_tokens, cfg["num_predict"])},
    }
    if response_format:
        payload["format"] = (
            response_format["json_schema"]["schema"]
            if response_format.get("type") == "json_schema" else "json"
        )
    try:
        with httpx.Client(timeout=cfg["timeout"], trust_env=False) as client:
            response = client.post(cfg["base_url"] + "/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.TimeoutException:
        raise RuntimeError("Local model request timed out") from None
    except httpx.HTTPStatusError as exc:
        message = "Local model not found; download the selected model" if exc.response.status_code == 404 else "Local model service rejected the request"
        raise RuntimeError(message) from None
    except (httpx.RequestError, ValueError):
        raise RuntimeError("Local model service unavailable or returned invalid data") from None
    if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
        raise RuntimeError("Local model returned invalid data")
    content = data["message"].get("content")
    # Ollama can return useful text together with done_reason=length when the
    # model reaches its prediction budget. Preserve that text for ordinary
    # conversational responses; JSON/planner callers still validate and reject
    # truncated output at their own parsing boundary. Never accept an empty
    # incomplete response because it would hide the real provider failure.
    if (not data.get("done") or data.get("done_reason") == "length") and not isinstance(content, str):
        raise RuntimeError("Local model response incomplete; adjust output limit or simplify request")
    if not isinstance(content, str) or not content.strip():
        if not data.get("done") or data.get("done_reason") == "length":
            raise RuntimeError("Local model response incomplete; adjust output limit or simplify request")
        raise RuntimeError("Local model returned an empty response")
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def _openai_completion(*, messages, temperature: float, max_tokens: int, **kwargs):
    """OpenAI and OpenAI-compatible endpoints; only ever a person's chosen model."""
    from types import SimpleNamespace

    model = current_model()
    response_format = kwargs.pop("response_format", None)
    if kwargs or model is None:
        raise ValueError("Unsupported OpenAI completion options")
    limit = "max_completion_tokens" if model.provider == "openai" else "max_tokens"
    if model.provider == "openai":
        max_tokens = max(max_tokens, REASONING_FLOOR)
    payload = {"model": model.name, "messages": messages, "temperature": temperature, limit: max_tokens}
    if response_format:
        payload["response_format"] = response_format
    try:
        with httpx.Client(timeout=300, trust_env=False) as client:
            url = f"{model.endpoint}/chat/completions"
            headers = {"Authorization": f"Bearer {model.api_key}"}
            response = client.post(url, headers=headers, json=payload)
            if response.status_code == 400 and "temperature" in response.text.lower():
                payload.pop("temperature")
                response = client.post(url, headers=headers, json=payload)
            if retune(payload, response.status_code, response.text):
                response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
    except httpx.HTTPStatusError as exc:
        raise own_failure(model, exc.response.status_code) from None
    except (httpx.RequestError, ValueError, KeyError, IndexError, TypeError):
        raise own_failure(model) from None
    if not isinstance(content, str) or not content.strip():
        raise ModelCallError(f"{model.name} returned an empty response.")
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def _is_transient_provider_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(token in message for token in (
        "timed out", "timeout", "unavailable", "connection", "temporarily",
    ))


def model_completion(*, messages, temperature: float = 0, max_tokens: int = 2048, **kwargs):
    """Call the configured provider and optionally use an explicit transient fallback."""
    provider = get_llm_provider()
    if own_model():  # never fall back to the company's model for someone's own
        return _model_completion_once(
            provider, messages=messages, temperature=temperature, max_tokens=max_tokens, **kwargs)
    try:
        return _model_completion_once(
            provider, messages=messages, temperature=temperature,
            max_tokens=max_tokens, **kwargs
        )
    except RuntimeError as primary_error:
        fallback, enabled = get_fallback_settings()
        if not enabled or not fallback or fallback == provider or not _is_transient_provider_error(primary_error):
            raise
        try:
            result = _model_completion_once(
                fallback, messages=messages, temperature=temperature,
                max_tokens=max_tokens, **kwargs
            )
            logger.warning("LLM fallback used: primary=%s fallback=%s reason=%s", provider, fallback, primary_error)
            return result
        except Exception:
            raise primary_error from None


def ollama_embedding(text: str) -> list[float]:
    """Create a local semantic embedding with a lazily loaded HF model."""
    global _EMBEDDER
    try:
        if _EMBEDDER is None:
            with _EMBEDDER_LOCK:
                if _EMBEDDER is None:
                    from sentence_transformers import SentenceTransformer
                    model_name = _clean_env(os.getenv("HF_EMBED_MODEL")) or "sentence-transformers/all-MiniLM-L6-v2"
                    _EMBEDDER = SentenceTransformer(model_name)
        vector = _EMBEDDER.encode(text[:4000], normalize_embeddings=True)
        return [float(value) for value in vector.tolist()]
    except Exception as exc:
        raise RuntimeError("Hugging Face embedding model unavailable") from exc


def warmup_ollama_models() -> None:
    """Load chat and Hugging Face embedding models once during startup."""
    # A tiny completion loads the configured chat model into Ollama memory.
    # Not fatal: a user may run with their own API key and no Ollama at all.
    try:
        model_completion(
            messages=[{"role": "user", "content": "Reply with OK."}],
            max_tokens=4,
            temperature=0,
        )
        ollama_embedding("warmup")
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Ollama is not ready (%s). Start Ollama, or add your own model key in the app.", exc
        )


def litellm_completion(
    prompt: str,
    *,
    max_tokens: int = 1024,
    temperature: float = 0,
    json_mode: bool = False,
) -> str:
    kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
    response = model_completion(
        messages=[{"role": "user", "content": prompt}],
        max_tokens=max_tokens,
        temperature=temperature,
        **kwargs,
    )
    content = response.choices[0].message.content
    return (content or "").strip()
