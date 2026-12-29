"""Auto mode and the effort setting."""

import asyncio
import unittest

from nova.code import agent
from nova.code.models import is_reasoning
from nova.llm.policy import ResolvedModel
from nova.llm.tool_calling import chat_with_tools


class AutoModeTests(unittest.TestCase):
    def _run(self, command, auto_run):
        asked, ran = [], []

        async def ask(kind, details):
            asked.append(kind)
            return False

        async def call_tool(name, args, **kwargs):
            ran.append(name)
            return {"ok": True, "data": {}}

        call = {"id": "c1", "name": "run_command", "arguments": {"command": command}}
        asyncio.run(agent._run_tool(call, "act", call_tool, ask, lambda *a: None, auto_run=auto_run))
        return asked, ran

    def test_auto_runs_a_command_without_asking(self):
        self.assertEqual(self._run("npm test", True), ([], ["run_command"]))

    def test_otherwise_it_asks(self):
        self.assertEqual(self._run("npm test", False), (["command"], []))

    def test_auto_never_pushes(self):
        self.assertEqual(self._run("git push", True), ([], []))


class EffortTests(unittest.TestCase):
    def test_only_openai_reasoning_models(self):
        for provider, name, expected in [("openai", "o3-mini", True), ("azure_openai", "gpt-5", True),
                                         ("azure_openai", "gpt-4o", False), ("anthropic", "claude-sonnet-5", False)]:
            self.assertEqual(is_reasoning(provider, name), expected, name)

    def test_effort_is_sent_only_to_a_model_that_takes_it(self):
        import json

        import httpx

        for name, expected in [("o3-mini", "high"), ("gpt-4o", None)]:
            sent = {}

            def reply(request, sent=sent):
                sent.update(json.loads(request.content))
                return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

            model = ResolvedModel(id="m", label=name, provider="openai", name=name, source="own", api_key="k",
                                  endpoint="https://api.openai.com/v1")
            asyncio.run(chat_with_tools([{"role": "user", "content": "hi"}], [], model=model, effort="high",
                                        transport=httpx.MockTransport(reply)))
            self.assertEqual(sent.get("reasoning_effort"), expected, name)


if __name__ == "__main__":
    unittest.main()
