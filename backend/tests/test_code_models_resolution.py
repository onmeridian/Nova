"""Nova Code sessions run on the user's models: old names, blocked models, switching, tool support."""

import asyncio
import os
import unittest
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nova.api.routes import code as code_routes
from nova.auth.dependencies import get_current_user
from nova.code.protocol import Envelope
from nova.code.runtime import SessionRuntime
from nova.code.sessions import SessionHub
from nova.code.store import MemoryStore
from nova.llm import policy
from nova.llm.context import current_model
from nova.settings import settings
from tests.test_code_tool_calling import AZURE_ENV

MAIN, SMALL = "nova:azure_openai:gpt-test", "nova:azure_openai:gpt-small"


def blocked(*ids):
    return mock.patch.object(policy, "get_policy", mock.AsyncMock(return_value={
        "blocked_models": list(ids), "byok_enabled": True, "byok_providers": []}))


class Base:
    def configure(self):
        self.store, self.hub = MemoryStore(), SessionHub()
        for patcher in (mock.patch.dict(os.environ, AZURE_ENV),
                        mock.patch.object(settings, "NOVA_CODE_MODELS", "Small=gpt-small"),
                        mock.patch.object(settings, "NOVA_MODELS", "ollama:Llama=llama3"),
                        mock.patch.object(settings, "NOVA_CODE_ENABLED", True),
                        mock.patch.object(settings, "REDIS_URL", ""),
                        mock.patch.object(code_routes, "hub", self.hub),
                        mock.patch.object(code_routes, "get_store", return_value=self.store)):
            patcher.start()
            self.addCleanup(patcher.stop)


class TurnTests(Base, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.configure()
        self.seen = []

        async def llm(messages, tools, on_text=None):
            self.seen.append(current_model().id)
            return {"content": "ok", "tool_calls": [], "total_tokens": 1}

        self.runtime = SessionRuntime(self.hub, llm=llm, store=self.store)

    async def turn(self, session):
        events = []
        self.hub.subscribe(session.id, "ui", events.append)
        self.runtime.on_event(session, Envelope(v=1, type="user.message", session_id=session.id,
                                                payload={"text": "hi"}), "ui")
        for _ in range(200):
            if any(e.type.value == "run.done" for e in events):
                break
            await asyncio.sleep(0.01)
        return events

    async def test_old_session_with_a_deployment_name_still_runs(self):
        await self.turn(self.hub.create("alice", "demo", model="gpt-small"))
        self.assertEqual(self.seen, [SMALL])

    async def test_blocked_model_ends_the_turn_without_calling(self):
        with blocked(SMALL):
            events = await self.turn(self.hub.create("alice", "demo", model=SMALL))
        self.assertEqual(self.seen, [])
        self.assertIn("blocked by your admin", " ".join(str(e.payload) for e in events))

    async def test_switching_model_applies_to_next_turn(self):
        session = self.hub.create("alice", "demo", model=SMALL)
        await self.turn(session)
        session.model = MAIN
        await self.turn(session)
        self.assertEqual(self.seen, [SMALL, MAIN])


class RouteTests(Base, unittest.TestCase):
    def setUp(self):
        self.configure()
        app = FastAPI()
        app.include_router(code_routes.router)
        app.dependency_overrides[get_current_user] = lambda: {"_id": "alice"}
        self.client = TestClient(app)

    def test_code_model_list_excludes_toolless(self):
        got = self.client.get("/api/code/models").json()
        self.assertEqual([m["id"] for m in got["models"]], [MAIN, SMALL])
        self.assertEqual(got["default"], MAIN)
        bad = self.client.post("/api/code/sessions", json={"workspace": "w", "model": "nova:ollama:llama3"})
        self.assertEqual(bad.status_code, 400)

    def test_session_model_can_be_changed_and_is_stored(self):
        sid = self.client.post("/api/code/sessions", json={"workspace": "w"}).json()["session_id"]
        changed = self.client.patch(f"/api/code/sessions/{sid}", json={"model": SMALL})
        self.assertEqual(changed.json(), {"model": SMALL, "model_label": "Small"}, changed.text)
        self.assertEqual(self.store.sessions[sid].model, SMALL)
        self.assertEqual(self.client.get(f"/api/code/sessions/{sid}").json()["model"], SMALL)
        refused = self.client.patch(f"/api/code/sessions/{sid}", json={"model": "nova:azure_openai:nope"})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(self.client.patch("/api/code/sessions/cs_nope", json={"model": SMALL}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
