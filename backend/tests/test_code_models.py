"""A model per Nova Code session: the configured list, the session's choice, and the deployment it calls."""

import asyncio
import os
import unittest
from unittest import mock

import httpx

from nova.code.protocol import Envelope
from nova.llm.context import current_model
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.code.store import MemoryStore
from nova.settings import settings
from tests.test_code_tool_calling import AZURE_ENV, TOOLS


class EndpointTests(unittest.TestCase):
    def test_endpoint_uses_given_deployment(self):
        from nova.llm.tool_calling import chat_with_tools, company_model

        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}],
                                             "usage": {"total_tokens": 1}})

        with mock.patch.dict(os.environ, AZURE_ENV):
            asyncio.run(chat_with_tools([{"role": "user", "content": "hi"}], TOOLS,
                                        transport=httpx.MockTransport(handler), model=company_model("gpt-other")))
            self.assertIn("/deployments/gpt-other/", seen["url"])
            asyncio.run(chat_with_tools([{"role": "user", "content": "hi"}], TOOLS,
                                        transport=httpx.MockTransport(handler)))
            self.assertIn("/deployments/gpt-test/", seen["url"])


class SessionModelRouteTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from nova.api.routes import code as code_routes
        from nova.auth.dependencies import get_current_user

        self.code_routes = code_routes
        self.store = MemoryStore()
        self.hub = SessionHub()
        app = FastAPI()
        app.include_router(code_routes.router)
        app.dependency_overrides[get_current_user] = lambda: {"_id": "alice"}
        for patcher in (mock.patch.dict(os.environ, AZURE_ENV),
                        mock.patch.object(settings, "NOVA_MODELS", ""),
                        mock.patch.object(settings, "NOVA_CODE_ENABLED", True),
                        mock.patch.object(settings, "REDIS_URL", ""),
                        mock.patch.object(settings, "NOVA_CODE_MODELS", "Big=gpt-big,Small=gpt-small"),
                        mock.patch.object(code_routes, "hub", self.hub),
                        mock.patch.object(code_routes, "get_store", return_value=self.store)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(app)

    def test_models_endpoint_lists_configured_models(self):
        got = self.client.get("/api/code/models").json()
        self.assertEqual([(m["id"], m["label"]) for m in got["models"]],
                         [("nova:azure_openai:gpt-test", "gpt-test"), ("nova:azure_openai:gpt-big", "Big"), ("nova:azure_openai:gpt-small", "Small")])
        self.assertEqual(got["default"], "nova:azure_openai:gpt-test")

    def test_session_create_rejects_unknown_model(self):
        bad = self.client.post("/api/code/sessions", json={"workspace": "w", "model": "gpt-nope"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["detail"], "Pick one of the configured models.")

    def test_session_remembers_model_after_restore(self):
        sid = self.client.post("/api/code/sessions", json={"workspace": "w", "model": "gpt-small"}).json()["session_id"]
        self.assertEqual(self.store.sessions[sid].model, "nova:azure_openai:gpt-small")
        with mock.patch.object(self.code_routes, "hub", SessionHub()):  # a restart: the hub forgot it
            got = self.client.get(f"/api/code/sessions/{sid}").json()
        self.assertEqual((got["model"], got["model_label"]), ("nova:azure_openai:gpt-small", "Small"))
        listed = self.client.get("/api/code/sessions").json()["sessions"]
        self.assertEqual(listed[0]["model"], "nova:azure_openai:gpt-small")

    def test_session_without_model_uses_default(self):
        sid = self.client.post("/api/code/sessions", json={"workspace": "w"}).json()["session_id"]
        got = self.client.get(f"/api/code/sessions/{sid}").json()
        self.assertEqual((got["model"], got["model_label"]), ("nova:azure_openai:gpt-test", "gpt-test"))


class RuntimeDeploymentTests(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_calls_llm_with_session_deployment(self):
        for patcher in (mock.patch.dict(os.environ, AZURE_ENV),
                        mock.patch.object(settings, "NOVA_CODE_MODELS", "Small=gpt-small")):
            patcher.start()
            self.addCleanup(patcher.stop)
        hub = SessionHub()
        session = hub.create("alice", "demo", model="gpt-small")
        seen = []

        async def llm(messages, tools, on_text=None):
            seen.append(current_model().name)
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        ui = []
        hub.subscribe(session.id, "ui", ui.append)
        rt = SessionRuntime(hub, llm=llm, store=MemoryStore())
        rt.on_event(session, Envelope(v=1, type="user.message", session_id=session.id, payload={"text": "hi"}), "ui")
        for _ in range(200):
            if any(e.type.value == "run.done" for e in ui):
                break
            await asyncio.sleep(0.01)
        self.assertEqual(seen, ["gpt-small"])


if __name__ == "__main__":
    unittest.main()
