"""OpenAI chat completions: OpenAI, Azure OpenAI and compatible endpoints."""

from __future__ import annotations

import json
from typing import Callable
from urllib.parse import quote


def parse_tool_call(call: dict) -> dict:
    function = call.get("function") or {}
    raw = function.get("arguments") or ""
    try:
        arguments = json.loads(raw) if raw else {}
        if not isinstance(arguments, dict):
            arguments = None
    except ValueError:
        arguments = None
    return {"id": call.get("id", ""), "name": function.get("name", ""), "arguments": arguments, "raw_arguments": raw}


def request(model, messages: list, tools: list, max_tokens: int, stream: bool) -> tuple[str, dict, dict]:
    payload: dict = {"messages": messages}
    if tools:
        payload.update(tools=tools, tool_choice="auto")
    if model.provider == "openai":  # reasoning models refuse temperature and max_tokens
        payload.update(model=model.name, max_completion_tokens=max_tokens)
    else:
        payload.update(temperature=0, max_tokens=max_tokens)
        if model.provider != "azure_openai":
            payload["model"] = model.name
    if stream:
        payload.update(stream=True, stream_options={"include_usage": True})
    if model.provider == "azure_openai":
        url = (f"{model.endpoint.rstrip('/')}/openai/deployments/{quote(model.name, safe='')}"
               f"/chat/completions?api-version={model.api_version}")
        return url, {"api-key": model.api_key}, payload
    return f"{model.endpoint.rstrip('/')}/chat/completions", {"Authorization": f"Bearer {model.api_key}"}, payload


AZURE_API_VERSION = "2024-12-01-preview"  # accepts structured replies and reasoning models
REASONING_FLOOR = 2048  # reasoning models spend the budget thinking; a small cap leaves no answer


def retune(payload: dict, status: int, body: str) -> bool:
    """Reasoning models refuse max_tokens and temperature; a deployment name doesn't say which it is.

    Changes the payload for a second try when the provider's refusal names either one.
    """
    if status != 400 or not ("max_tokens" in body or "temperature" in body):
        return False
    if "max_tokens" not in payload and "temperature" not in payload:
        return False
    if "max_tokens" in payload:
        payload["max_completion_tokens"] = max(payload.pop("max_tokens"), REASONING_FLOOR)
    for name in ("temperature", "top_p", "frequency_penalty", "presence_penalty"):
        payload.pop(name, None)
    return True


def _cut_off(finish_reason) -> dict:
    return {"truncated": True} if finish_reason == "length" else {}


def parse_reply(data: dict) -> dict:
    message = data["choices"][0]["message"]
    return {
        "content": message.get("content") or "",
        "tool_calls": [parse_tool_call(c) for c in message.get("tool_calls") or []],
        "total_tokens": int((data.get("usage") or {}).get("total_tokens") or 0),
        **_cut_off(data["choices"][0].get("finish_reason")),
    }


class Stream:
    def __init__(self, on_text: Callable[[str], None]):
        self.on_text = on_text
        self.text: list[str] = []
        self.calls: dict[int, dict] = {}
        self.tokens = 0
        self.finish_reason = None

    def feed(self, data: str) -> bool:
        """One SSE data line. True when the reply is complete."""
        if data == "[DONE]":
            return True
        chunk = json.loads(data)
        if chunk.get("usage"):
            self.tokens = int(chunk["usage"].get("total_tokens") or 0)
        for choice in chunk.get("choices") or []:
            self.finish_reason = choice.get("finish_reason") or self.finish_reason
            d = choice.get("delta") or {}
            if d.get("content"):
                self.text.append(d["content"])
                self.on_text(d["content"])
            for piece in d.get("tool_calls") or []:
                self._merge(piece)
        return False

    def _merge(self, piece: dict) -> None:
        call = self.calls.setdefault(int(piece.get("index", 0)), {"id": "", "name": "", "arguments": ""})
        if piece.get("id"):
            call["id"] = piece["id"]
        function = piece.get("function") or {}
        if function.get("name"):
            call["name"] += function["name"]
        if function.get("arguments"):
            call["arguments"] += function["arguments"]

    def result(self) -> dict:
        return {
            "content": "".join(self.text),
            "tool_calls": [parse_tool_call({"id": c["id"],
                                            "function": {"name": c["name"], "arguments": c["arguments"]}})
                           for _, c in sorted(self.calls.items())],
            "total_tokens": self.tokens,
            **_cut_off(self.finish_reason),
        }
