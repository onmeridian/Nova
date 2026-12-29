"""Tool calling on each provider: same history in, same {content, tool_calls, total_tokens} out."""

import asyncio
import json
import os
import unittest
from unittest import mock

import httpx

from nova.llm.context import ModelCallError, use_model
from nova.llm.tool_calling import (ToolCallingUnavailable, chat_with_tools, chat_with_tools_stream,
                                   company_model)
from tests.test_code_tool_calling import AZURE_ENV, TOOLS
from tests.test_model_context import own

EXPECTED_CALLS = [
    {"id": "c1", "name": "read_file", "arguments": {"path": "a.py"}, "raw_arguments": '{"path": "a.py"}'},
    {"id": "c2", "name": "run", "arguments": {"cmd": "ls"}, "raw_arguments": '{"cmd": "ls"}'},
]

HISTORY = [
    {"role": "system", "content": "You code."},
    {"role": "user", "content": [{"type": "text", "text": "fix this"},
                                 {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}]},
    {"role": "assistant", "content": "Reading.", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.py"}'}},
        {"id": "c2", "type": "function", "function": {"name": "run", "arguments": '{"cmd": "ls"}'}}]},
    {"role": "tool", "tool_call_id": "c1", "content": "x = 1"},
    {"role": "tool", "tool_call_id": "c2", "content": "a.py"},
]


def sse(events):
    return "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events)


def delta(index, **function):
    piece = {"index": index, "function": {k: v for k, v in function.items() if k != "id"}}
    if "id" in function:
        piece["id"] = function["id"]
    return {"choices": [{"delta": {"tool_calls": [piece]}}]}


OPENAI_STREAM = sse([
    {"choices": [{"delta": {"content": "Read"}}]},
    {"choices": [{"delta": {"content": "ing."}}]},
    delta(0, id="c1", name="read_file", arguments='{"pa'),
    delta(0, arguments='th": "a'),
    delta(0, arguments='.py"}'),
    delta(1, id="c2", name="run", arguments='{"cmd": "ls"}'),
    {"choices": [], "usage": {"total_tokens": 30}},
    "[DONE]",
])


def block(index, **delta_fields):
    return {"type": "content_block_delta", "index": index, "delta": delta_fields}


ANTHROPIC_STREAM = sse([
    {"type": "message_start", "message": {"usage": {"input_tokens": 20, "output_tokens": 1}}},
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    block(0, type="text_delta", text="Read"),
    block(0, type="text_delta", text="ing."),
    {"type": "content_block_start", "index": 1,
     "content_block": {"type": "tool_use", "id": "c1", "name": "read_file", "input": {}}},
    block(1, type="input_json_delta", partial_json='{"pa'),
    block(1, type="input_json_delta", partial_json='th": "a'),
    block(1, type="input_json_delta", partial_json='.py"}'),
    {"type": "content_block_start", "index": 2,
     "content_block": {"type": "tool_use", "id": "c2", "name": "run", "input": {}}},
    block(2, type="input_json_delta", partial_json='{"cmd": "ls"}'),
    {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 10}},
    {"type": "message_stop"},
])


class Base(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, AZURE_ENV)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.requests = []

    def transport(self, response):
        def handle(request):
            self.requests.append((str(request.url), dict(request.headers), json.loads(request.content)))
            return response

        return httpx.MockTransport(handle)

    def stream(self, model, body):
        text = []
        reply = asyncio.run(chat_with_tools_stream(
            HISTORY, TOOLS, on_text=text.append, model=model,
            transport=self.transport(httpx.Response(200, text=body))))
        return reply, text

    def ask(self, model, data, tools=TOOLS):
        return asyncio.run(chat_with_tools(HISTORY, tools, model=model,
                                           transport=self.transport(httpx.Response(200, json=data))))


class StreamTests(Base):
    def check(self, model, body):
        reply, text = self.stream(model, body)
        self.assertEqual(text, ["Read", "ing."])
        self.assertEqual(reply, {"content": "Reading.", "tool_calls": EXPECTED_CALLS, "total_tokens": 30})

    def test_stream_parsing_openai(self):
        self.check(own("openai"), OPENAI_STREAM)

    def test_stream_parsing_anthropic(self):
        self.check(own("anthropic"), ANTHROPIC_STREAM)

    def test_anthropic_stream_error_event_raises(self):
        with self.assertRaises(RuntimeError):
            self.stream(own("anthropic"), sse([{"type": "error", "error": {"type": "overloaded_error"}}]))


class RequestTests(Base):
    def test_anthropic_request_conversion(self):
        reply = self.ask(own("anthropic"), {
            "content": [{"type": "text", "text": "ok"},
                        {"type": "tool_use", "id": "c9", "name": "run", "input": {"cmd": "pwd"}}],
            "usage": {"input_tokens": 5, "output_tokens": 2}})
        self.assertEqual((reply["content"], reply["total_tokens"]), ("ok", 7))
        self.assertEqual(reply["tool_calls"][0]["arguments"], {"cmd": "pwd"})
        url, headers, body = self.requests[0]
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"]), ("own-key", "2023-06-01"))
        self.assertEqual(body["system"], "You code.")
        self.assertEqual(body["tools"], [{"name": "read_file", "description": "",
                                          "input_schema": {"type": "object"}}])
        self.assertEqual([m["role"] for m in body["messages"]], ["user", "assistant", "user"])
        self.assertEqual(body["messages"][0]["content"][1],
                         {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                      "data": "QUJD"}})
        self.assertEqual([b["type"] for b in body["messages"][1]["content"]], ["text", "tool_use", "tool_use"])
        self.assertEqual(body["messages"][1]["content"][1]["input"], {"path": "a.py"})
        self.assertEqual(body["messages"][2]["content"], [
            {"type": "tool_result", "tool_use_id": "c1", "content": "x = 1"},
            {"type": "tool_result", "tool_use_id": "c2", "content": "a.py"}])

    def test_openai_and_azure_urls_and_headers(self):
        data = {"choices": [{"message": {"content": "hi"}}], "usage": {"total_tokens": 1}}
        for model in (own("openai"), own("openai_compatible"), own("azure_openai")):
            self.ask(model, data)
        with use_model(own("openai")):  # no model argument: the request's model
            self.ask(None, data, tools=[])
        (openai_url, openai_headers, openai_body), (compat_url, _, compat_body), (azure_url, azure_headers, _), \
            (_, _, no_tools_body) = self.requests
        self.assertEqual(openai_url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(openai_headers["authorization"], "Bearer own-key")
        self.assertEqual((openai_body["model"], openai_body["max_completion_tokens"]), ("m1", 16000))
        self.assertNotIn("temperature", openai_body)
        self.assertEqual(compat_url, "https://llm.example.com/v1/chat/completions")
        self.assertEqual(compat_body["max_tokens"], 16000)
        self.assertIn("/openai/deployments/m1/chat/completions", azure_url)
        self.assertEqual(azure_headers["api-key"], "own-key")
        self.assertNotIn("tools", no_tools_body)

    def test_company_model_name_uses_the_company_credentials(self):
        self.ask(company_model("gpt-other"), {"choices": [{"message": {"content": "hi"}}]})
        url, headers, _ = self.requests[0]
        self.assertIn("/deployments/gpt-other/", url)
        self.assertEqual(headers["api-key"], "secret-key-123")

    def test_rejected_own_key_message_has_no_key(self):
        for model in (own("openai", key="sk-SECRET"), own("anthropic", key="sk-SECRET")):
            with self.subTest(provider=model.provider), self.assertRaises(ModelCallError) as caught:
                asyncio.run(chat_with_tools(HISTORY, TOOLS, model=model, transport=self.transport(
                    httpx.Response(401, json={"error": "bad key sk-SECRET"}))))
            self.assertIn("key was rejected", str(caught.exception))
            self.assertNotIn("SECRET", str(caught.exception))

    def test_model_without_tools_is_unavailable(self):
        from dataclasses import replace

        with self.assertRaisesRegex(ToolCallingUnavailable, "cannot use tools"):
            self.ask(replace(own("openai"), supports_tools=False), {})


if __name__ == "__main__":
    unittest.main()


class NoListenerTests(unittest.IsolatedAsyncioTestCase):
    """The summarizer and the digester stream with no one listening."""

    async def test_streaming_without_on_text_returns_the_reply(self):
        import json
        from unittest.mock import patch

        import httpx

        from nova.llm import tool_calling
        from nova.llm.policy import ResolvedModel

        def answer(request):
            body = "data: " + json.dumps({"choices": [{"delta": {"content": "short"}}]}) + "\n\ndata: [DONE]\n\n"
            return httpx.Response(200, text=body)

        model = ResolvedModel(id="nova:azure_openai:d", label="d", provider="azure_openai", name="d", source="nova",
                              api_key="k", endpoint="https://example.invalid", api_version="v")
        with patch.object(tool_calling, "_client",
                          lambda transport: httpx.AsyncClient(transport=httpx.MockTransport(answer))):
            reply = await tool_calling.chat_streaming_with_fallback(
                [{"role": "user", "content": "hi"}], [], on_text=None, model=model)
        self.assertEqual(reply["content"], "short")
