"""Anthropic Messages API. History is kept in the OpenAI format and converted on the way out."""

from __future__ import annotations

import json
from typing import Callable

from nova.llm.providers.openai_chat import parse_tool_call


def _blocks(content) -> list[dict]:
    if not isinstance(content, list):
        return [{"type": "text", "text": content}] if content else []
    blocks = []
    for part in content:
        if part.get("type") == "text" and part.get("text"):
            blocks.append({"type": "text", "text": part["text"]})
        elif part.get("type") == "image_url":
            url = part["image_url"]["url"]
            header, _, data = url.partition(";base64,")
            blocks.append({"type": "image", "source": {
                "type": "base64", "media_type": header[5:] or "image/jpeg", "data": data}})
    return blocks


def _arguments(raw: str) -> dict:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def convert(messages: list) -> tuple[str, list]:
    system: list[str] = []
    out: list[dict] = []
    for message in messages:
        role, content = message.get("role"), message.get("content")
        if role == "system":
            system.extend(b["text"] for b in _blocks(content) if b["type"] == "text")
            continue
        if role == "tool":
            role, blocks = "user", [{"type": "tool_result", "tool_use_id": message.get("tool_call_id", ""),
                                     "content": content or ""}]
        else:
            blocks = _blocks(content)
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                blocks.append({"type": "tool_use", "id": call.get("id", ""), "name": function.get("name", ""),
                               "input": _arguments(function.get("arguments"))})
        if not blocks:
            continue
        if out and out[-1]["role"] == role:  # turns must alternate; tool results share one turn
            out[-1]["content"] += blocks
        else:
            out.append({"role": role, "content": blocks})
    if not out or out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": [{"type": "text", "text": "Continue."}]})
    return "\n\n".join(system), out


def request(model, messages: list, tools: list, max_tokens: int, stream: bool) -> tuple[str, dict, dict]:
    system, converted = convert(messages)
    payload: dict = {"model": model.name, "messages": converted, "max_tokens": max_tokens}
    if system:
        payload["system"] = system
    if tools:
        payload["tools"] = [{"name": t["function"]["name"],
                             "description": t["function"].get("description", ""),
                             "input_schema": t["function"].get("parameters") or {"type": "object"}}
                            for t in tools]
    if stream:
        payload["stream"] = True
    headers = {"x-api-key": model.api_key, "anthropic-version": model.api_version or "2023-06-01"}
    if model.source == "nova" or ".azure.com/" in model.endpoint:  # Claude on Azure Foundry expects this header
        headers["api-key"] = model.api_key
    return f"{model.endpoint.rstrip('/')}/v1/messages", headers, payload


def _cut_off(stop_reason) -> dict:
    return {"truncated": True} if stop_reason == "max_tokens" else {}


def parse_reply(data: dict) -> dict:
    blocks = data["content"]
    usage = data.get("usage") or {}
    return {
        "content": "".join(b.get("text", "") for b in blocks if b.get("type") == "text"),
        "tool_calls": [parse_tool_call({"id": b.get("id", ""), "function": {
            "name": b.get("name", ""), "arguments": json.dumps(b.get("input") or {})}})
            for b in blocks if b.get("type") == "tool_use"],
        "total_tokens": int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0),
        **_cut_off(data.get("stop_reason")),
    }


class Stream:
    def __init__(self, on_text: Callable[[str], None]):
        self.on_text = on_text
        self.text: list[str] = []
        self.calls: dict[int, dict] = {}
        self.input_tokens = self.output_tokens = 0
        self.stop_reason = None

    def feed(self, data: str) -> bool:
        """One SSE data line. True when the reply is complete."""
        event = json.loads(data)
        kind = event.get("type")
        if kind == "message_start":
            self.input_tokens = int((event["message"].get("usage") or {}).get("input_tokens") or 0)
        elif kind == "content_block_start" and event["content_block"].get("type") == "tool_use":
            block = event["content_block"]
            self.calls[event["index"]] = {"id": block.get("id", ""), "name": block.get("name", ""), "arguments": ""}
        elif kind == "content_block_delta":
            delta = event["delta"]
            if delta.get("type") == "text_delta" and delta.get("text"):
                self.text.append(delta["text"])
                self.on_text(delta["text"])
            elif delta.get("type") == "input_json_delta":
                self.calls[event["index"]]["arguments"] += delta.get("partial_json", "")
        elif kind == "message_delta":
            self.stop_reason = (event.get("delta") or {}).get("stop_reason") or self.stop_reason
            self.output_tokens = int((event.get("usage") or {}).get("output_tokens") or 0)
        elif kind == "error":
            raise ValueError("The stream reported an error")
        return kind == "message_stop"

    def result(self) -> dict:
        return {
            "content": "".join(self.text),
            "tool_calls": [parse_tool_call({"id": c["id"],
                                            "function": {"name": c["name"], "arguments": c["arguments"]}})
                           for _, c in sorted(self.calls.items())],
            "total_tokens": self.input_tokens + self.output_tokens,
            **_cut_off(self.stop_reason),
        }
