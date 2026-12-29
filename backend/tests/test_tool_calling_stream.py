import asyncio
import json
import os
import unittest
from unittest.mock import patch

import httpx

from nova.llm import tool_calling
from nova.llm.tool_calling import chat_streaming_with_fallback, chat_with_tools, chat_with_tools_stream

AZURE_ENV = {
    "LLM_PROVIDER": "azure_openai",
    "AZURE_OPENAI_ENDPOINT": "https://example.openai.azure.com/",
    "AZURE_OPENAI_DEPLOYMENT_NAME": "gpt-test",
    "AZURE_OPENAI_API_KEY": "secret-key-123",
    "AZURE_OPENAI_API_VERSION": "2024-12-01-preview",
}
TOOLS = [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}]
MESSAGES = [{"role": "user", "content": "hi"}]


def sse(*chunks):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def delta(**d):
    return {"choices": [{"index": 0, "delta": d}]}


def usage(n):
    return {"choices": [], "usage": {"total_tokens": n}}


def run_stream(handler):
    pieces = []
    with patch.dict(os.environ, AZURE_ENV):
        result = asyncio.run(chat_with_tools_stream(MESSAGES, TOOLS, on_text=pieces.append,
                                                    transport=httpx.MockTransport(handler)))
    return result, pieces


class StreamTests(unittest.TestCase):
    def test_stream_text_pieces_and_usage(self):
        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return sse(delta(role="assistant", content=""), delta(content="Hel"), delta(content="lo"), usage(17))

        result, pieces = run_stream(handler)
        self.assertEqual(pieces, ["Hel", "lo"])
        self.assertEqual(result, {"content": "Hello", "tool_calls": [], "total_tokens": 17})
        self.assertTrue(seen["body"]["stream"])
        self.assertEqual(seen["body"]["stream_options"], {"include_usage": True})

    def test_stream_assembles_parallel_tool_calls(self):
        args_a = json.dumps({"path": "a.py"})
        args_b = json.dumps({"pattern": "def x", "path": "src"})
        chunks = [delta(role="assistant", content=None, tool_calls=[
            {"index": 0, "id": "call_a", "type": "function", "function": {"name": "read_file", "arguments": ""}}])]
        chunks += [delta(tool_calls=[{"index": 0, "function": {"arguments": ch}}]) for ch in args_a]
        chunks.append(delta(tool_calls=[
            {"index": 1, "id": "call_b", "type": "function", "function": {"name": "search", "arguments": ""}}]))
        chunks += [delta(tool_calls=[{"index": 1, "function": {"arguments": args_b[i:i + 3]}}])
                   for i in range(0, len(args_b), 3)]
        chunks.append(usage(30))
        streamed, pieces = run_stream(lambda request: sse(*chunks))

        whole = {"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "call_a", "type": "function", "function": {"name": "read_file", "arguments": args_a}},
            {"id": "call_b", "type": "function", "function": {"name": "search", "arguments": args_b}}]}}],
            "usage": {"total_tokens": 30}}
        with patch.dict(os.environ, AZURE_ENV):
            expected = asyncio.run(chat_with_tools(MESSAGES, TOOLS, transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=whole))))
        self.assertEqual(streamed, expected)
        self.assertEqual(pieces, [])

    def test_stream_errors_map_like_non_stream(self):
        with self.assertRaises(RuntimeError) as caught:
            run_stream(lambda request: httpx.Response(401, json={"error": "no"}))
        self.assertEqual(str(caught.exception), "Azure OpenAI request failed (401)")


class FallbackTests(unittest.TestCase):
    def test_fallback_when_stream_fails_before_text(self):
        calls = []

        async def broken_stream(messages, tools, *, on_text, **kw):
            raise RuntimeError("Azure OpenAI service unavailable or returned invalid data")

        async def whole(messages, tools, **kw):
            calls.append(1)
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        with patch.object(tool_calling, "chat_with_tools_stream", broken_stream), \
                patch.object(tool_calling, "chat_with_tools", whole):
            result = asyncio.run(chat_streaming_with_fallback(MESSAGES, TOOLS, on_text=lambda t: None))
        self.assertEqual((result["content"], calls), ("ok", [1]))

    def test_no_fallback_after_text_was_sent(self):
        async def half_stream(messages, tools, *, on_text, **kw):
            on_text("par")
            raise RuntimeError("Azure OpenAI request timed out")

        async def whole(messages, tools, **kw):
            raise AssertionError("must not be called")

        with patch.object(tool_calling, "chat_with_tools_stream", half_stream), \
                patch.object(tool_calling, "chat_with_tools", whole):
            with self.assertRaises(RuntimeError):
                asyncio.run(chat_streaming_with_fallback(MESSAGES, TOOLS, on_text=lambda t: None))


if __name__ == "__main__":
    unittest.main()
