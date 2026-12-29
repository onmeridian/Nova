import asyncio
import json
import os
import unittest
from unittest.mock import patch

import httpx

from nova.llm.tool_calling import ToolCallingUnavailable, chat_with_tools

AZURE_ENV = {
    "LLM_PROVIDER": "azure_openai",
    "AZURE_OPENAI_ENDPOINT": "https://example.openai.azure.com/",
    "AZURE_OPENAI_DEPLOYMENT_NAME": "gpt-test",
    "AZURE_OPENAI_API_KEY": "secret-key-123",
    "AZURE_OPENAI_API_VERSION": "2024-12-01-preview",
}
TOOLS = [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}]


def run(coro):
    return asyncio.run(coro)


def reply(message, total_tokens=42):
    return {"choices": [{"message": message}], "usage": {"total_tokens": total_tokens}}


class ToolCallingTests(unittest.TestCase):
    def call(self, handler):
        with patch.dict(os.environ, AZURE_ENV):
            return run(chat_with_tools([{"role": "user", "content": "hi"}], TOOLS,
                                       transport=httpx.MockTransport(handler)))

    def test_sends_tools_to_the_deployment(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["key"] = request.headers.get("api-key")
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json=reply({"content": "hello"}))

        result = self.call(handler)
        self.assertEqual(seen["url"], "https://example.openai.azure.com/openai/deployments/gpt-test"
                                      "/chat/completions?api-version=2024-12-01-preview")
        self.assertEqual(seen["key"], "secret-key-123")
        self.assertEqual(seen["body"]["tools"], TOOLS)
        self.assertEqual(seen["body"]["tool_choice"], "auto")
        self.assertEqual(result, {"content": "hello", "tool_calls": [], "total_tokens": 42})

    def test_parses_tool_calls(self):
        call = {"id": "call_1", "type": "function",
                "function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}

        def handler(request):
            return httpx.Response(200, json=reply({"content": None, "tool_calls": [call]}))

        result = self.call(handler)
        self.assertEqual(result["content"], "")
        self.assertEqual(result["tool_calls"], [
            {"id": "call_1", "name": "read_file", "arguments": {"path": "a.py"}, "raw_arguments": '{"path": "a.py"}'},
        ])

    def test_malformed_arguments_are_kept_raw(self):
        call = {"id": "c", "type": "function", "function": {"name": "read_file", "arguments": "{oops"}}

        def handler(request):
            return httpx.Response(200, json=reply({"content": "", "tool_calls": [call]}))

        tc = self.call(handler)["tool_calls"][0]
        self.assertIsNone(tc["arguments"])
        self.assertEqual(tc["raw_arguments"], "{oops")

    def test_http_error_does_not_leak_the_key(self):
        def handler(request):
            return httpx.Response(500, text="boom secret-key-123")

        with self.assertRaises(RuntimeError) as ctx:
            self.call(handler)
        self.assertIn("500", str(ctx.exception))
        self.assertNotIn("secret-key-123", str(ctx.exception))

    def test_other_providers_are_refused_clearly(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "ollama"}):
            with self.assertRaises(ToolCallingUnavailable) as ctx:
                run(chat_with_tools([], TOOLS))
        self.assertIn("azure_openai", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
