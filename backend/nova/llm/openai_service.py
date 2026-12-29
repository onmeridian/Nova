import os
from types import SimpleNamespace
import httpx
from openai import APIStatusError, AsyncAzureOpenAI, AsyncOpenAI, OpenAIError, BadRequestError
from nova.llm.providers.openai_chat import retune
from nova.llm.context import current_model, own_failure, own_model
from nova.llm.settings import (
    get_llm_provider,
    get_anthropic_settings,
    get_ollama_settings,
)
from nova.settings import settings
from nova.observability.logger import get_logger

logger = get_logger(__name__)


def _budget_instruction(max_tokens: int) -> str:
    return (
        f"Keep your response concise, well-structured, and strictly within ~{max_tokens} "
        "output tokens so it always finishes completely without getting cut off mid-sentence or mid-code."
    )


def _with_system_budget(messages: list[dict], max_tokens: int) -> list[dict]:
    instruction = _budget_instruction(max_tokens)
    out = [dict(m) for m in messages]
    if out and out[0].get("role") == "system" and isinstance(out[0].get("content"), str):
        out[0]["content"] = f"{out[0]['content'].rstrip()}\n\n{instruction}".strip()
    else:
        out.insert(0, {"role": "system", "content": instruction})
    return out


def _parse_base64_image(img_b64: str) -> tuple[str, str]:
    """Return (media_type, raw_base64) from a raw base64 string or data URL."""
    if img_b64.startswith("data:") and ";base64," in img_b64:
        header, data = img_b64.split(";base64,", 1)
        media_type = header[5:] or "image/jpeg"
        return media_type, data
    return "image/jpeg", img_b64


async def _generate_anthropic_chat_completion(messages: list, model: str = None):
    cfg = get_anthropic_settings()
    model_name = cfg["model"] if current_model() else model or cfg["model"]

    system_parts: list[str] = []
    raw_chat_messages: list[dict] = []
    for msg in messages or []:
        role = str(msg.get("role", "user")).strip().lower()
        text = msg.get("content", "")
        images = msg.get("images") or []
        if role == "system":
            if isinstance(text, str) and text.strip():
                system_parts.append(text.strip())
            continue

        anthropic_role = "assistant" if role == "assistant" else "user"
        if images:
            blocks: list[dict] = []
            if isinstance(text, str) and text:
                blocks.append({"type": "text", "text": text})
            for img_b64 in images:
                media_type, raw_b64 = _parse_base64_image(img_b64)
                blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": raw_b64,
                    },
                })
            if blocks:
                raw_chat_messages.append({"role": anthropic_role, "content": blocks})
        elif isinstance(text, str) and text.strip():
            raw_chat_messages.append({"role": anthropic_role, "content": text})

    # Anthropic requires strictly alternating user/assistant turns starting with user.
    chat_messages: list[dict] = []
    for msg in raw_chat_messages:
        if chat_messages and chat_messages[-1]["role"] == msg["role"]:
            prev = chat_messages[-1]["content"]
            curr = msg["content"]
            if isinstance(prev, str) and isinstance(curr, str):
                chat_messages[-1]["content"] = f"{prev}\n\n{curr}"
            else:
                prev_blocks = [{"type": "text", "text": prev}] if isinstance(prev, str) else list(prev)
                curr_blocks = [{"type": "text", "text": curr}] if isinstance(curr, str) else list(curr)
                chat_messages[-1]["content"] = prev_blocks + curr_blocks
        else:
            chat_messages.append(msg)

    if chat_messages and chat_messages[0]["role"] == "assistant":
        chat_messages.insert(0, {"role": "user", "content": "Continue."})

    effective_max_tokens = cfg["max_tokens"]
    system_parts.append(_budget_instruction(effective_max_tokens))

    if not chat_messages:
        chat_messages = [{"role": "user", "content": "\n\n".join(system_parts) or "Hello"}]
        system_parts = []

    payload: dict = {
        "model": model_name,
        "messages": chat_messages,
        "max_tokens": effective_max_tokens,
    }
    raw_temp = os.getenv("ANTHROPIC_TEMPERATURE", "").strip()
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

    async def _post_anthropic(req_payload: dict) -> dict:
        try:
            async with httpx.AsyncClient(timeout=cfg["timeout"], trust_env=False) as client:
                response = await client.post(url, headers=headers, json=req_payload)
                if response.status_code == 400 and "temperature" in req_payload and "temperature" in response.text.lower():
                    req_payload.pop("temperature", None)
                    response = await client.post(url, headers=headers, json=req_payload)
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException:
            raise RuntimeError("Anthropic request timed out") from None
        except httpx.HTTPStatusError as exc:
            if own_model():  # the body can contain their key: don't even read it
                raise own_failure(own_model(), exc.response.status_code) from None
            body = ""
            try:
                body = exc.response.text[:500]
            except Exception:
                pass
            logger.error("Anthropic HTTP %s from %s: %s", exc.response.status_code, url, body)
            raise RuntimeError(f"Anthropic request failed ({exc.response.status_code}): {body}") from None
        except (httpx.RequestError, ValueError):
            if own_model():
                raise own_failure(own_model()) from None
            raise RuntimeError("Anthropic service unavailable or returned invalid data") from None

    def _extract_anthropic_text_and_usage(resp_data: dict) -> tuple[str, int, int]:
        blocks = resp_data.get("content") if isinstance(resp_data, dict) else None
        if not isinstance(blocks, list):
            raise RuntimeError("Anthropic returned invalid data")
        text = "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        raw_usage = resp_data.get("usage") if isinstance(resp_data, dict) else None
        raw_usage = raw_usage if isinstance(raw_usage, dict) else {}
        return text, int(raw_usage.get("input_tokens") or 0), int(raw_usage.get("output_tokens") or 0)

    data = await _post_anthropic(payload)
    content, prompt_tokens, completion_tokens = _extract_anthropic_text_and_usage(data)
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Anthropic returned an empty response")

    if isinstance(data, dict) and data.get("stop_reason") == "max_tokens":
        cont_payload = dict(payload)
        cont_payload["messages"] = chat_messages + [
            {"role": "assistant", "content": content},
            {
                "role": "user",
                "content": "Your previous response was cut off at the token limit. Continue cleanly from where it stopped and finish concisely without repeating earlier text.",
            },
        ]
        try:
            cont_data = await _post_anthropic(cont_payload)
            cont_text, cont_in, cont_out = _extract_anthropic_text_and_usage(cont_data)
            if cont_text:
                content = f"{content}{cont_text}"
                prompt_tokens += cont_in
                completion_tokens += cont_out
        except Exception as exc:
            logger.warning("Anthropic continuation failed; returning initial output: %s", exc)

    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )
    return content, usage


async def _generate_ollama_chat_completion(messages: list, model: str = None):
    cfg = get_ollama_settings()
    model_name = cfg["model"] if current_model() else model or cfg["model"]

    formatted_messages: list[dict] = []
    for msg in messages or []:
        entry: dict = {
            "role": str(msg.get("role", "user")).strip().lower(),
            "content": msg.get("content", ""),
        }
        if msg.get("images"):
            entry["images"] = [_parse_base64_image(img)[1] for img in msg["images"]]
        formatted_messages.append(entry)

    effective_max_tokens = cfg["num_predict"]
    formatted_messages = _with_system_budget(formatted_messages, effective_max_tokens)

    payload = {
        "model": model_name,
        "messages": formatted_messages,
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {
            "temperature": 0.7,
            "num_ctx": cfg["num_ctx"],
            "num_predict": effective_max_tokens,
        },
    }

    async def _post_ollama(req_payload: dict) -> dict:
        try:
            async with httpx.AsyncClient(timeout=cfg["timeout"], trust_env=False) as client:
                response = await client.post(f"{cfg['base_url']}/api/chat", json=req_payload)
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException:
            raise RuntimeError("Local model request timed out") from None
        except httpx.HTTPStatusError as exc:
            msg = (
                "Local model not found; download the selected model"
                if exc.response.status_code == 404
                else "Local model service rejected the request"
            )
            raise RuntimeError(msg) from None
        except (httpx.RequestError, ValueError):
            raise RuntimeError("Local model service unavailable or returned invalid data") from None

    data = await _post_ollama(payload)
    if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
        raise RuntimeError("Local model returned invalid data")
    content = data["message"].get("content")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Local model returned an empty response")

    prompt_tokens = int(data.get("prompt_eval_count") or 0)
    completion_tokens = int(data.get("eval_count") or 0)

    if data.get("done_reason") == "length":
        cont_payload = dict(payload)
        cont_payload["messages"] = formatted_messages + [
            {"role": "assistant", "content": content},
            {
                "role": "user",
                "content": "Your previous response was cut off at the token limit. Continue cleanly from where it stopped and finish concisely without repeating earlier text.",
            },
        ]
        try:
            cont_data = await _post_ollama(cont_payload)
            cont_text = (cont_data.get("message") or {}).get("content") if isinstance(cont_data, dict) else None
            if isinstance(cont_text, str) and cont_text:
                content = f"{content}{cont_text}"
                prompt_tokens += int(cont_data.get("prompt_eval_count") or 0)
                completion_tokens += int(cont_data.get("eval_count") or 0)
        except Exception as exc:
            logger.warning("Ollama continuation failed; returning initial output: %s", exc)

    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )
    return content, usage


def _multimodal(messages: list) -> list:
    formatted = []
    for msg in messages:
        if msg.get("images"):
            content = [{"type": "text", "text": msg["content"]}]
            for img_b64 in msg["images"]:
                url = img_b64 if img_b64.startswith("data:") else f"data:image/jpeg;base64,{img_b64}"
                content.append({"type": "image_url", "image_url": {"url": url}})
            formatted.append({"role": msg["role"], "content": content})
        else:
            formatted.append({"role": msg["role"], "content": msg["content"]})
    return formatted


async def _own_chat_completion(client, name: str, messages: list):
    """A person's own model: no sampling options (several reject them), errors in our words only."""
    model = own_model()
    limit = "max_tokens" if model.provider == "openai_compatible" else "max_completion_tokens"
    try:
        response = await client.chat.completions.create(
            model=name, messages=_multimodal(messages), **{limit: 4096})
    except APIStatusError as exc:
        raise own_failure(model, exc.status_code) from None
    except OpenAIError:
        raise own_failure(model) from None
    return response.choices[0].message.content or "", response.usage


async def generate_chat_completion(messages: list, model: str = None):
    """Generate a chat reply with the request's chosen model, else the configured provider.

    `model` (a deployment name) is used only when no model was chosen for the request.
    """
    provider = get_llm_provider()
    if provider == "anthropic":
        return await _generate_anthropic_chat_completion(messages, model=model)
    if provider == "ollama":
        return await _generate_ollama_chat_completion(messages, model=model)

    chosen, own = current_model(), own_model()
    no_redirects = {"http_client": httpx.AsyncClient(follow_redirects=False, timeout=300)} if own else {}
    if provider in ("openai", "openai_compatible"):
        client = AsyncOpenAI(api_key=chosen.api_key, base_url=chosen.endpoint, **no_redirects)
        deployment_name = chosen.name
    else:
        endpoint = chosen.endpoint if chosen else settings.AZURE_OPENAI_ENDPOINT
        api_key = chosen.api_key if chosen else settings.AZURE_OPENAI_API_KEY
        deployment_name = chosen.name if chosen else model or settings.AZURE_OPENAI_DEPLOYMENT_NAME
        if not endpoint or not api_key:
            logger.error("Azure OpenAI credentials missing")
            raise ValueError("Azure OpenAI is not configured. Ask your admin.")
        client = AsyncAzureOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version="2025-01-01-preview",
            **no_redirects,
        )

    if own:
        return await _own_chat_completion(client, deployment_name, messages)

    formatted_messages = _multimodal(messages)

    azure_max_tokens = 8192
    formatted_messages = _with_system_budget(formatted_messages, azure_max_tokens)

    async def create(**options):
        try:
            return await client.chat.completions.create(**options)
        except BadRequestError as exc:  # a reasoning deployment refuses the sampling options
            if not retune(options, 400, str(exc)):
                raise
            return await client.chat.completions.create(**options)

    try:
        response = await create(
            model=deployment_name,
            messages=formatted_messages,
            temperature=0.7,
            max_tokens=azure_max_tokens,
            top_p=0.95,
            frequency_penalty=0,
            presence_penalty=0,
            stop=None,
            stream=False
        )
        content = response.choices[0].message.content
        usage = response.usage
        if response.choices[0].finish_reason == "length" and content:
            try:
                cont = await create(
                    model=deployment_name,
                    messages=formatted_messages + [
                        {"role": "assistant", "content": content},
                        {
                            "role": "user",
                            "content": "Your previous response was cut off at the token limit. Continue cleanly from where it stopped and finish concisely without repeating earlier text.",
                        },
                    ],
                    temperature=0.7,
                    max_tokens=azure_max_tokens,
                    top_p=0.95,
                    stream=False,
                )
                cont_text = cont.choices[0].message.content
                if cont_text:
                    content = f"{content}{cont_text}"
                    if usage and cont.usage:
                        usage = SimpleNamespace(
                            prompt_tokens=(usage.prompt_tokens or 0) + (cont.usage.prompt_tokens or 0),
                            completion_tokens=(usage.completion_tokens or 0) + (cont.usage.completion_tokens or 0),
                            total_tokens=(usage.total_tokens or 0) + (cont.usage.total_tokens or 0),
                        )
            except Exception as cont_exc:
                logger.warning("Azure OpenAI continuation failed; returning initial output: %s", cont_exc)
        return content, usage
    except Exception as e:
        logger.error(f"Error in OpenAI service: {e}", exc_info=True)
        raise e
