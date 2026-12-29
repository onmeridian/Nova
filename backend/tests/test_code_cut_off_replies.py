"""A reply that hits the output limit must have room, say so, and tell the model what to do."""

import asyncio
import json
import os
import unittest
from unittest.mock import patch

import httpx

from nova.llm.policy import ResolvedModel
from nova.llm.tool_calling import chat_with_tools, chat_with_tools_stream
from tests.test_code_agent import FakeLLM, Harness, call
from tests.test_tool_calling_stream import AZURE_ENV, MESSAGES, TOOLS, delta, sse, usage

CLAUDE = ResolvedModel(id="nova:anthropic:c", label="c", provider="anthropic", name="claude-opus-5-5",
                       source="nova", api_key="k", endpoint="https://api.example.test", api_version="2023-06-01")
HALF = '{"path": "App.jsx", "content": "import Rea'


def events(*chunks):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks)
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def claude_write(stop_reason, partial):
    return events(
        {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
        {"type": "content_block_start", "index": 0,
         "content_block": {"type": "tool_use", "id": "t1", "name": "write_file"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": partial}},
        {"type": "message_delta", "delta": {"stop_reason": stop_reason}, "usage": {"output_tokens": 9}},
        {"type": "message_stop"},
    )


def azure(run, handler, **kwargs):
    with patch.dict(os.environ, AZURE_ENV):
        return asyncio.run(run(MESSAGES, TOOLS, transport=httpx.MockTransport(handler), **kwargs))


class RoomTests(unittest.TestCase):
    def sent(self, run, response, model=None, **kwargs):
        bodies = []

        def handler(request):
            bodies.append(json.loads(request.content))
            return response

        if model is None:
            azure(run, handler, **kwargs)
        else:
            asyncio.run(run(MESSAGES, TOOLS, model=model, transport=httpx.MockTransport(handler), **kwargs))
        return bodies[0]

    def test_a_streamed_claude_reply_has_room_for_a_whole_file(self):
        body = self.sent(chat_with_tools_stream, claude_write("tool_use", "{}"), CLAUDE, on_text=lambda _: None)
        self.assertEqual(body["max_tokens"], 64000)

    def test_without_streaming_claude_asks_for_less_so_the_request_does_not_time_out(self):
        reply = httpx.Response(200, json={"content": [], "usage": {}, "stop_reason": "end_turn"})
        self.assertEqual(self.sent(chat_with_tools, reply, CLAUDE)["max_tokens"], 16000)

    def test_openai_models_get_what_the_common_deployments_allow(self):
        body = self.sent(chat_with_tools_stream, sse(usage(1)), on_text=lambda _: None)
        self.assertEqual(body["max_tokens"], 16000)

    def test_a_model_that_refuses_the_larger_limit_still_works(self):
        for stream in (True, False):
            sizes = []

            def handler(request, sizes=sizes, stream=stream):
                body = json.loads(request.content)
                size = body.get("max_tokens") or body.get("max_completion_tokens")
                sizes.append(size)
                if size > 4096:
                    return httpx.Response(400, json={"error": {"message": "max_tokens is too large"}})
                return sse(usage(1)) if stream else httpx.Response(200, json={"choices": [{"message": {}}]})

            if stream:
                azure(chat_with_tools_stream, handler, on_text=lambda _: None)
            else:
                azure(chat_with_tools, handler)
            self.assertEqual(sizes[-1], 4096, f"stream={stream}")
            self.assertLessEqual(len(sizes), 3)


class SaysSoTests(unittest.TestCase):
    def test_openai_replies_that_hit_the_limit_say_so(self):
        cut = {"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]}
        streamed = azure(chat_with_tools_stream, lambda r: sse(delta(content="a"), cut), on_text=lambda _: None)
        self.assertTrue(streamed["truncated"])
        whole = {"choices": [{"message": {"content": "a"}, "finish_reason": "length"}]}
        self.assertTrue(azure(chat_with_tools, lambda r: httpx.Response(200, json=whole))["truncated"])

    def test_claude_replies_that_hit_the_limit_say_so(self):
        def stream(stop_reason):
            return asyncio.run(chat_with_tools_stream(
                MESSAGES, TOOLS, model=CLAUDE, on_text=lambda _: None,
                transport=httpx.MockTransport(lambda r: claude_write(stop_reason, HALF))))

        self.assertTrue(stream("max_tokens")["truncated"])
        self.assertNotIn("truncated", stream("tool_use"))
        whole = {"content": [], "usage": {}, "stop_reason": "max_tokens"}
        reply = asyncio.run(chat_with_tools(MESSAGES, TOOLS, model=CLAUDE, transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json=whole))))
        self.assertTrue(reply["truncated"])


class CutOffLLM(FakeLLM):
    """Its first reply hits the output limit."""

    async def __call__(self, messages, tools, on_text=None):
        reply = await super().__call__(messages, tools, on_text)
        return {**reply, "truncated": True} if len(self.seen) == 1 else reply


class AgentTests(unittest.TestCase):
    def first_result(self, calls):
        harness = Harness()
        harness.run(CutOffLLM(("", calls)))
        step = next(p for kind, p in harness.events if kind == "agent.step" and p["call_id"] == calls[-1]["id"])
        return harness, step

    def test_a_cut_off_call_is_not_run_and_the_model_is_told_to_go_smaller(self):
        for args, raw in ((None, HALF), ({}, ""), ({}, "{}")):
            harness, step = self.first_result([call("write_file", args, raw=raw)])
            self.assertEqual(step["error"]["code"], "reply_cut_off", raw)
            self.assertIn("smaller pieces", step["error"]["message"])
            self.assertEqual(harness.tool_calls, [])
            self.assertIn("smaller pieces", harness.history[-2]["content"])

    def test_a_call_finished_before_the_cut_still_runs(self):
        done = call("read_file", {"path": "a.py"}, id="c1")
        cut = call("write_file", None, id="c2", raw=HALF)
        harness, step = self.first_result([done, cut])
        self.assertEqual([op for op, _ in harness.tool_calls], ["read_file"])
        self.assertEqual(step["error"]["code"], "reply_cut_off")


if __name__ == "__main__":
    unittest.main()
