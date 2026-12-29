"""Findings of the slice 7c review."""

import asyncio
import json
import os
import pathlib
import re
import unittest
from unittest import mock

import httpx

from nova.llm.context import ModelCallError, use_model
from nova.llm.policy import ResolvedModel

REAL_ASYNC = httpx.AsyncClient
KEY = "sk-own-SECRET"


def model(provider="anthropic", source="own", name="m"):
    endpoint = {"anthropic": "https://api.anthropic.com", "azure_openai": "https://x.openai.azure.com"}.get(
        provider, "https://api.openai.com/v1")
    return ResolvedModel(id=f"{source}:c:{name}", label=name, provider=provider, name=name, source=source,
                         api_key=KEY, endpoint=endpoint, api_version="2024-10-21")


class KeyAndProviderTests(unittest.TestCase):
    def test_own_anthropic_key_only_goes_to_anthropic(self):
        from nova.llm.base_factory import LLMFactory

        with mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "https://company.example/anthropic",
                                          "ANTHROPIC_API_URL": "https://company.example/anthropic"}):
            with use_model(model()):
                llm = LLMFactory.get_llm()
        self.assertEqual(llm.anthropic_api_url, "https://api.anthropic.com")

    def test_a_chosen_ollama_model_is_the_one_the_crew_steps_use(self):
        from nova.llm import factory

        with mock.patch.object(factory, "LLM") as crew, mock.patch.dict(os.environ, {"OLLAMA_MODEL": "llama3.1"}):
            with use_model(model("ollama", "nova", "qwen3")):
                factory._get_crewai_llm()
        self.assertEqual(crew.call_args.kwargs["model"], "ollama/qwen3")

    def test_reasoning_deployments_get_the_other_parameters(self):
        from nova.llm import tool_calling

        sent = []

        def answer(request):
            body = json.loads(request.content)
            sent.append(body)
            if "max_tokens" in body:
                return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'"}})
            if body.get("stream"):
                return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        with mock.patch.object(tool_calling, "_client",
                               lambda t: REAL_ASYNC(transport=httpx.MockTransport(answer))):
            for call in (tool_calling.chat_with_tools([], [], model=model("azure_openai")),
                         tool_calling.chat_with_tools_stream([], [], on_text=lambda s: None,
                                                             model=model("azure_openai"))):
                self.assertEqual(asyncio.run(call)["content"], "ok")
        self.assertIn("max_completion_tokens", sent[-1])
        self.assertNotIn("temperature", sent[-1])

    def test_reasoning_deployments_work_for_plain_completions_and_the_probe(self):
        from nova.llm import probe, settings as llm_settings

        def answer(request):
            body = json.loads(request.content)
            if "max_tokens" in body:
                return httpx.Response(400, text="Unsupported parameter: 'max_tokens'")
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        real = httpx.Client
        with mock.patch.object(llm_settings.httpx, "Client",
                               lambda **kw: real(transport=httpx.MockTransport(answer))):
            with use_model(model("azure_openai")):
                reply = llm_settings.model_completion(messages=[{"role": "user", "content": "hi"}])
        self.assertEqual(reply.choices[0].message.content, "ok")
        with mock.patch.object(probe, "TRANSPORT", httpx.MockTransport(answer)):
            found = asyncio.run(probe.probe("azure_openai", "https://x.openai.azure.com", KEY, "2024-10-21", ["o3"]))
        self.assertTrue(found["ok"], found)

    def test_dns_lookups_do_not_run_on_the_event_loop(self):
        for path in ("nova/llm/policy.py", "nova/llm/connections.py", "nova/api/routes/models.py"):
            source = pathlib.Path(path).read_text(encoding="utf-8")
            self.assertEqual(re.findall(r"check_public_https\(", source), [], path)
            self.assertIn("to_thread(check_public_https", source)


class OwnKeyErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_on_a_rejected_anthropic_key_says_so_and_logs_nothing_of_the_body(self):
        from nova.llm import openai_service

        def answer(request):
            return httpx.Response(401, text=f"bad key {KEY}")

        with mock.patch.object(openai_service.httpx, "AsyncClient",
                               lambda **kw: REAL_ASYNC(transport=httpx.MockTransport(answer))):
            with use_model(model()), self.assertNoLogs("nova", level="ERROR"):
                with self.assertRaises(ModelCallError) as caught:
                    await openai_service.generate_chat_completion([{"role": "user", "content": "hi"}])
        self.assertIn("key was rejected", str(caught.exception))

    async def test_the_builder_never_logs_an_own_provider_error(self):
        from langchain_core.runnables import RunnableLambda

        from nova.agents.builder import blueprint

        def boom(_):
            raise RuntimeError(f"401 {KEY}")

        class Llm(RunnableLambda):
            def invoke(self, *a, **k):
                return boom(None)

        with mock.patch.object(blueprint, "get_llm_provider", lambda **kw: Llm(boom)):
            with use_model(model()), self.assertLogs(blueprint.logger.name, level="WARNING") as logs:
                with self.assertRaises(ModelCallError):
                    blueprint.AgentBuilder.build("make me an agent", "u", catalog_tools=[])
        self.assertNotIn(KEY, "\n".join(logs.output))

    async def test_a_custom_agent_failure_keeps_the_key_message(self):
        from nova.agents.runtime.service import _public_failure

        failure = _public_failure(ModelCallError("Your Anthropic key was rejected; check it in Settings → Models."),
                                  "t", "a", "u")
        self.assertEqual(failure.status_code, 502)
        self.assertIn("key was rejected", failure.detail)

    async def test_the_final_answer_step_does_not_swallow_it(self):
        source = pathlib.Path("nova/orchestration/steps/execute.py").read_text(encoding="utf-8")
        self.assertRegex(source, r"except ModelCallError:[^\n]*\n\s+raise\n\s+except Exception:\n\s+raw = f\"### Final Answer")


class QuotaTests(unittest.IsolatedAsyncioTestCase):
    async def run_agent(self, kind):
        from nova.agents import service

        quota = mock.AsyncMock()
        with mock.patch.object(service, "_model_for_run", mock.AsyncMock(return_value=model())), \
             mock.patch.object(service, "get_accessible_agent", mock.AsyncMock(return_value={"agent_kind": kind})), \
             mock.patch.object(service, "run_agent", mock.AsyncMock(return_value={})), \
             mock.patch("nova.auth.quota.enforce_daily_quota", quota):
            await service.run_agent_with_quota("a", mock.Mock(chat_id=None), "u", None)
        return quota.await_count

    async def test_only_agents_that_use_the_own_model_skip_the_quota(self):
        self.assertEqual(await self.run_agent("custom"), 0)
        self.assertEqual(await self.run_agent("prebuilt"), 1)

    async def test_direct_chat_on_an_own_key_is_not_counted(self):
        from nova.api.routes.azure_ai import openai as route

        from fastapi import FastAPI

        app = FastAPI()
        app.include_router(route.router)
        app.dependency_overrides[route.get_current_user] = lambda: {"_id": "u"}
        for dependency in route.router.routes[0].dependencies[:-1]:  # the rate limiter
            app.dependency_overrides[dependency.dependency] = lambda: None
        body = {"messages": [{"role": "user", "content": "hi"}]}
        quota = mock.AsyncMock()
        for chosen, counted in ((model(), 0), (model(source="nova"), 1)):
            quota.reset_mock()
            with mock.patch.object(route, "enforce_daily_quota", quota), \
                 mock.patch.object(route, "model_for_request", mock.AsyncMock(return_value=chosen)), \
                 mock.patch.object(route, "generate_chat_completion", mock.AsyncMock(return_value=("ok", None))), \
                 mock.patch.object(route, "increment_hit_count", mock.AsyncMock()), \
                 mock.patch.object(route, "check_output", mock.AsyncMock()):
                async with REAL_ASYNC(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
                    reply = await client.post("/api/openai/chat", json=body)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(quota.await_count, counted)


class CodeSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from nova.code.runtime import SessionRuntime
        from nova.code.sessions import SessionHub
        from nova.code.store import MemoryStore, SessionRecord

        self.hub = SessionHub()
        self.session = self.hub.create("alice", "demo", "act", "nova:azure_openai:old")
        self.store = MemoryStore()
        await self.store.save_session(SessionRecord(
            id=self.session.id, owner_id="alice", workspace="demo", mode="act", created_at=self.session.created,
            last_active=self.session.created, model="nova:azure_openai:old"))
        self.events, self.seen, self.asked = [], [], []
        self.hub.subscribe(self.session.id, "ui", self.events.append)

        async def llm(messages, tools, on_text=None):
            self.seen.append(messages)
            return {"content": "ok", "tool_calls": [], "total_tokens": 7}

        self.runtime = SessionRuntime(self.hub, llm=llm, store=self.store)

        async def driver(sid, op, args, call_id=None):
            if op == "read_file" and args["path"].startswith("big"):
                return {"ok": True, "data": {"content": "x" * 190_000, "sha256": "s"}}
            return {"ok": False, "error": {"code": "not_found", "message": "No such file."}}

        self.runtime.call_driver = driver
        self.hub.has_role = lambda sid, role: True

    async def send(self, **payload):
        from nova.code.protocol import Envelope

        before = sum(e.type.value == "run.done" for e in self.events)
        self.runtime.on_event(self.session, Envelope(v=1, type="user.message", session_id=self.session.id,
                                                     payload={"text": "go", **payload}), "ui")
        for _ in range(300):
            if sum(e.type.value in ("run.done", "error") for e in self.events) > before:
                return
            await asyncio.sleep(0.01)
        self.fail([e.type.value for e in self.events])

    async def test_a_model_changed_on_another_copy_is_used(self):
        record = await self.store.get_session(self.session.id, "alice")
        record.model = "nova:azure_openai:new"
        await self.store.save_session(record)

        async def chosen(owner, stored):
            self.asked.append(stored)
            return None

        with mock.patch("nova.code.runtime._model_for", chosen):
            await self.send()
        self.assertEqual(set(self.asked), {"nova:azure_openai:new"})

    async def test_own_key_turns_are_outside_the_daily_limit(self):
        from nova.code import usage
        from nova.settings import settings

        async def own(owner, stored):
            return model("azure_openai")

        with mock.patch("nova.code.runtime._model_for", own), \
             mock.patch.object(settings, "NOVA_CODE_DAILY_TOKENS", 0):
            before = usage.get_usage().today("alice")
            await self.send()
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(usage.get_usage().today("alice"), before)

    async def test_attachments_too_big_for_the_model_are_refused_and_not_kept(self):
        with mock.patch("nova.code.runtime._model_for", mock.AsyncMock(return_value=None)):
            await self.send(files=[f"big{n}.txt" for n in range(5)])
        self.assertEqual(self.seen, [])
        done = [e for e in self.events if e.type.value == "run.done"][-1]
        self.assertIn("too large", done.payload["message"])
        self.assertEqual(self.runtime._state(self.session.id).history, [])

    async def test_attachments_are_not_kept_when_the_model_call_fails(self):
        async def broken(messages, tools, on_text=None):
            raise RuntimeError("context length exceeded")

        self.runtime.llm = broken
        await self.send(files=["big.txt"])
        self.assertEqual(self.runtime._state(self.session.id).history, [])


if __name__ == "__main__":
    unittest.main()
