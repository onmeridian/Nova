"""Each request runs on its own person's chosen model; with none chosen, today's behaviour."""

import asyncio
import json
import os
import unittest
from unittest import mock

import httpx

from nova.llm import policy, settings as llm_settings
from nova.llm.context import current_model, use_model
from nova.llm.policy import ModelUnavailable, ResolvedModel

REAL_CLIENT = httpx.Client  # captured before any test replaces httpx.Client

AZURE = {"LLM_PROVIDER": "azure_openai", "AZURE_OPENAI_ENDPOINT": "https://company.openai.azure.com",
         "AZURE_OPENAI_API_KEY": "company-key", "AZURE_OPENAI_DEPLOYMENT_NAME": "gpt-4o",
         "LLM_ENABLE_FALLBACK": "false"}


def own(provider, key="own-key", name="m1", endpoint=""):
    endpoint = endpoint or {"openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com",
                            "azure_openai": "https://mine.openai.azure.com",
                            "openai_compatible": "https://llm.example.com/v1"}[provider]
    version = {"azure_openai": "2024-02-15-preview", "anthropic": "2023-06-01"}.get(provider, "")
    return ResolvedModel(id=f"own:AB:{name}", label=name, provider=provider, name=name, source="own",
                         api_key=key, endpoint=endpoint, api_version=version)


class Recorder:
    """Stands in for httpx.Client inside nova.llm.settings."""

    def __init__(self, status=200):
        self.calls, self.status = [], status

    def __call__(self, **kwargs):
        assert kwargs.get("follow_redirects", False) is False
        def handle(request):
            self.calls.append((str(request.url), dict(request.headers), json.loads(request.content)))
            if "anthropic" in request.url.host:
                body = {"content": [{"type": "text", "text": "hi"}]}
            else:
                body = {"choices": [{"message": {"content": "hi"}}]}
            return httpx.Response(self.status, json=body)

        return REAL_CLIENT(transport=httpx.MockTransport(handle))


class ContextTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, AZURE, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def complete(self, model, status=200):
        rec = Recorder(status)
        with mock.patch.object(llm_settings.httpx, "Client", rec), use_model(model):
            llm_settings.model_completion(messages=[{"role": "user", "content": "q"}])
        return rec.calls

    def test_model_completion_uses_the_context_model(self):
        url, headers, body = self.complete(own("openai"))[0]
        self.assertEqual((url, headers["authorization"], body["model"]),
                         ("https://api.openai.com/v1/chat/completions", "Bearer own-key", "m1"))
        url, headers, body = self.complete(own("openai_compatible"))[0]
        self.assertTrue(url.startswith("https://llm.example.com/v1/chat/completions"))
        url, headers, _ = self.complete(own("azure_openai"))[0]
        self.assertTrue(url.startswith("https://mine.openai.azure.com/openai/deployments/m1/"))
        self.assertEqual(headers["api-key"], "own-key")
        url, headers, body = self.complete(own("anthropic"))[0]
        self.assertTrue(url.startswith("https://api.anthropic.com/v1/messages"))
        self.assertEqual((headers["x-api-key"], body["model"]), ("own-key", "m1"))

    def test_no_context_keeps_todays_behaviour(self):
        url, headers, _ = self.complete(None)[0]
        self.assertTrue(url.startswith("https://company.openai.azure.com/openai/deployments/gpt-4o/"))
        self.assertEqual(headers["api-key"], "company-key")

    def test_company_settings_ignore_the_persons_model(self):
        with use_model(own("azure_openai")):
            self.assertEqual(llm_settings.get_llm_provider(), "azure_openai")
            self.assertEqual(llm_settings.company_llm_provider(), "azure_openai")
            self.assertEqual(llm_settings.get_azure_openai_settings()["api_key"], "own-key")
            self.assertEqual(llm_settings.get_azure_openai_settings(company=True)["api_key"], "company-key")

    def test_rejected_own_key_is_reported_without_it_and_never_falls_back(self):
        os.environ.update(LLM_ENABLE_FALLBACK="true", LLM_FALLBACK_PROVIDER="anthropic", ANTHROPIC_API_KEY="co")
        with self.assertRaises(RuntimeError) as caught:
            self.complete(own("openai", key="sk-SECRET"), status=401)
        self.assertIn("key was rejected", str(caught.exception))
        self.assertNotIn("SECRET", str(caught.exception))
        for status in (429, 503):
            with self.subTest(status=status):
                rec = Recorder(status)
                with mock.patch.object(llm_settings.httpx, "Client", rec), use_model(own("openai")), \
                        self.assertRaises(RuntimeError):
                    llm_settings.model_completion(messages=[{"role": "user", "content": "q"}])
                self.assertEqual(len(rec.calls), 1)


class RequestModelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, AZURE, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_concurrent_requests_keep_their_own_model(self):
        async def request(model):
            with use_model(model):
                await asyncio.sleep(0.02)
                in_thread = await asyncio.to_thread(lambda: current_model().api_key)
                return current_model().api_key, in_thread

        got = await asyncio.gather(request(own("openai", "alice-key")), request(own("openai", "bob-key")))
        self.assertEqual(got, [("alice-key", "alice-key"), ("bob-key", "bob-key")])
        self.assertIsNone(current_model())

    async def test_blocked_model_is_refused_for_old_sessions(self):
        blocked = {"blocked_models": ["nova:azure_openai:gpt-4o"], "byok_enabled": True, "byok_providers": []}
        with mock.patch.object(policy, "get_policy", mock.AsyncMock(return_value=blocked)):
            with self.assertRaisesRegex(ModelUnavailable, "blocked"):
                await policy.model_for_request("system", "nova:azure_openai:gpt-4o")

    async def test_company_only_replaces_own_model(self):
        with mock.patch.object(policy, "default_model_for", mock.AsyncMock(return_value="own:AB:m1")):
            got = await policy.model_for_request("system", None, company_only=True)
        self.assertEqual((got.source, got.api_key), ("nova", "company-key"))

    async def test_a_model_already_chosen_by_the_caller_is_kept(self):
        with use_model(own("openai")):
            got = await policy.model_for_request("system", None)
        self.assertEqual(got.api_key, "own-key")

    async def test_nothing_configured_means_todays_behaviour(self):
        os.environ["LLM_PROVIDER"] = "azure_openai"
        del os.environ["AZURE_OPENAI_API_KEY"]
        self.assertIsNone(await policy.model_for_request("system", None))

    async def test_title_no_longer_uses_saved_azure_credentials_silently(self):
        from nova.api.routes import chat

        self.assertFalse(hasattr(chat, "get_user_credentials"))
        from nova.api.routes.azure_ai import openai as azure_route

        self.assertFalse(hasattr(azure_route, "get_user_credentials"))


class RunAgentTests(unittest.IsolatedAsyncioTestCase):
    async def run_with(self, model):
        from nova.agents import service
        from nova.agents.schemas import AgentRunRequest

        seen = []

        async def execute(*args):
            seen.append(current_model())
            return {"ok": True}

        quota = mock.AsyncMock()
        with mock.patch.object(service, "model_for_request", mock.AsyncMock(return_value=model)), \
                mock.patch.object(service, "_execute_agent", execute), \
                mock.patch.object(service, "get_accessible_agent",
                                  mock.AsyncMock(return_value={"agent_kind": "custom"})), \
                mock.patch("nova.auth.quota.enforce_daily_quota", quota):
            await service.run_agent_with_quota("a", AgentRunRequest(message="q"), "u1")
        return seen, quota

    async def test_own_key_runs_skip_the_daily_quota(self):
        seen, quota = await self.run_with(own("openai"))
        self.assertEqual(seen[0].api_key, "own-key")
        quota.assert_not_awaited()
        self.assertIsNone(current_model())

    async def test_company_model_runs_count_against_the_quota(self):
        _, quota = await self.run_with(None)
        quota.assert_awaited_once()

    async def test_refused_model_is_a_409_and_nothing_runs(self):
        from fastapi import HTTPException

        from nova.agents import service
        from nova.agents.schemas import AgentRunRequest

        refused = mock.AsyncMock(side_effect=ModelUnavailable("x is blocked by your admin."))
        with mock.patch.object(service, "model_for_request", refused), \
                mock.patch.object(service, "_execute_agent", mock.AsyncMock()) as execute, \
                mock.patch.object(service, "_record_error_to_history", mock.AsyncMock()) as record, \
                self.assertRaises(HTTPException) as caught:
            await service.run_agent_with_quota("a", AgentRunRequest(message="q"), "u1")
        self.assertEqual((caught.exception.status_code, "blocked" in caught.exception.detail), (409, True))
        execute.assert_not_awaited()
        record.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
