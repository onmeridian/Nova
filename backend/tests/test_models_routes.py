"""The models API: per-user choice, company policy, connections; keys never come back."""

import logging
import os
import unittest
from unittest import mock

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nova.api.routes import models as routes
from nova.auth.dependencies import get_current_user
from nova.llm import connections, net_guard, policy, probe
from nova.secrets import key_vault
from nova.settings import settings
from tests.fake_users import USER, FakeUsers
from tests.test_llm_connections import fake_dns

OTHER = "0123456789abcdef01234567"
KEY = "sk-ant-TOPSECRET-7f2c"
AZURE = {"LLM_PROVIDER": "azure_openai", "AZURE_OPENAI_ENDPOINT": "https://x.openai.azure.com",
         "AZURE_OPENAI_API_KEY": "company-key", "AZURE_OPENAI_DEPLOYMENT_NAME": "gpt-4o"}
MAIN, MINI = "nova:azure_openai:gpt-4o", "nova:azure_openai:gpt-4o-mini"
BODY = {"provider": "anthropic", "label": "Mine", "models": ["claude-sonnet-4"], "key": KEY}


class FakeSettingsCollection:
    def __init__(self):
        self.docs = {}

    async def find_one(self, flt):
        return dict(self.docs[flt["_id"]]) if flt["_id"] in self.docs else None

    async def update_one(self, flt, update, upsert=False):
        self.docs.setdefault(flt["_id"], {"_id": flt["_id"]}).update(update["$set"])


class ModelRouteTests(unittest.TestCase):
    def setUp(self):
        self.users = FakeUsers(USER, OTHER)
        self.platform = FakeSettingsCollection()
        for patcher in (
                mock.patch.dict(os.environ, AZURE, clear=False),
                mock.patch.object(settings, "NOVA_MODELS", "gpt-4o-mini"),
                mock.patch.object(settings, "NOVA_CODE_MODELS", ""),
                mock.patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode()),
                mock.patch.object(key_vault, "_fernet", None),
                mock.patch.object(connections, "get_users_collection", lambda: self.users),
                mock.patch.object(key_vault, "get_users_collection", lambda: self.users),
                mock.patch.object(policy, "get_users_collection", lambda: self.users),
                mock.patch.object(policy, "_settings_collection", lambda: self.platform),
                mock.patch.object(net_guard.socket, "getaddrinfo", fake_dns)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app = FastAPI()
        self.app.include_router(routes.router)
        for dep in routes.LIMITERS:
            self.app.dependency_overrides[dep] = lambda: None
        self.user = {"_id": USER}
        self.app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(self.app)

    def mine(self):
        return self.client.get("/api/models").json()

    def ids(self):
        return [m["id"] for m in self.mine()["models"]]

    def as_admin(self, fn):
        before, self.user = self.user, {"_id": OTHER, "is_admin": True}
        try:
            return fn()
        finally:
            self.user = before

    def block(self, **policy_fields):
        return self.as_admin(lambda: self.client.put("/api/admin/models/policy", json=policy_fields))

    def test_lists_company_models_and_defaults(self):
        got = self.mine()
        self.assertEqual([m["id"] for m in got["models"]], [MAIN, MINI])
        self.assertEqual(got["defaults"], {"chat": MAIN, "code": MAIN})
        self.assertEqual([c["state"] for c in got["company"]], ["on", "on"])

    def test_user_hides_a_company_model_only_for_themselves(self):
        self.client.put("/api/models/prefs", json={"hidden": [MAIN], "default_chat": MINI})
        self.assertEqual(self.ids(), [MINI])
        self.assertEqual(self.mine()["defaults"]["chat"], MINI)
        self.assertEqual([c["state"] for c in self.mine()["company"]], ["hidden", "on"])
        self.user = {"_id": OTHER}
        self.assertEqual(self.ids(), [MAIN, MINI])

    def test_blocked_model_is_gone_for_everyone_and_shows_blocked(self):
        self.assertEqual(self.block(blocked_models=[MINI]).status_code, 200)
        self.assertEqual(self.ids(), [MAIN])
        self.assertEqual([c["state"] for c in self.mine()["company"]], ["on", "blocked"])

    def test_policy_needs_admin(self):
        self.assertEqual(self.client.get("/api/admin/models/policy").status_code, 403)
        self.assertEqual(self.client.put("/api/admin/models/policy", json={"byok_enabled": False}).status_code, 403)

    def test_own_connection_adds_models(self):
        made = self.client.post("/api/models/connections", json=BODY)
        self.assertEqual(made.status_code, 201, made.text)
        own = f"own:{made.json()['id']}:claude-sonnet-4"
        self.assertEqual(self.ids(), [MAIN, MINI, own])
        self.assertEqual(self.client.delete(f"/api/models/connections/{made.json()['id']}").status_code, 204)
        self.assertEqual(self.ids(), [MAIN, MINI])
        self.assertEqual(self.client.delete("/api/models/connections/NOPE").status_code, 404)

    def test_byok_off_hides_own_models_and_refuses_new_connections(self):
        self.client.post("/api/models/connections", json=BODY)
        self.block(byok_enabled=False)
        self.assertEqual(self.ids(), [MAIN, MINI])
        self.assertEqual(self.client.post("/api/models/connections", json=BODY).status_code, 403)
        self.block(byok_enabled=True, byok_providers=["openai"])
        self.assertEqual(self.ids(), [MAIN, MINI])
        self.assertEqual(self.client.post("/api/models/connections", json=BODY).status_code, 403)

    def test_key_never_appears_in_responses_or_errors(self):
        seen = []

        def rejects(request):
            seen.append(request.headers.get("x-api-key"))
            return httpx.Response(401, json={"error": f"invalid x-api-key {KEY}"})

        def explodes(request):
            raise httpx.ConnectError(f"boom {KEY}")

        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug("start")
            bodies = [self.client.post("/api/models/connections", json=BODY).text]
            for handler in (rejects, explodes):
                with mock.patch.object(probe, "TRANSPORT", httpx.MockTransport(handler)):
                    result = self.client.post("/api/models/connections/test", json=BODY)
                    bodies.append(result.text)
                    self.assertFalse(result.json()["ok"])
            bodies.append(self.client.get("/api/models").text)
        self.assertEqual(seen, [KEY])
        for text in bodies + logs.output:
            self.assertNotIn("TOPSECRET", text)

    def test_a_saved_connection_can_be_tested(self):
        made = self.client.post("/api/models/connections", json=BODY).json()
        ok = httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [{"id": "claude-sonnet-4"}]}))
        with mock.patch.object(probe, "TRANSPORT", ok):
            result = self.client.post("/api/models/connections/test", json={"id": made["id"]}).json()
        self.assertEqual((result["ok"], result["models"]), (True, ["claude-sonnet-4"]))
        self.assertTrue(self.mine()["connections"][0]["last_test_ok"])


class ResolveTests(ModelRouteTests):
    def run_async(self, coro):
        import asyncio
        return asyncio.run(coro)

    def test_resolve_company_and_own(self):
        company = self.run_async(policy.resolve(USER, MAIN))
        self.assertEqual((company.provider, company.name, company.api_key, company.endpoint),
                         ("azure_openai", "gpt-4o", "company-key", "https://x.openai.azure.com"))
        self.assertNotIn("company-key", repr(company))
        made = self.client.post("/api/models/connections", json=BODY).json()
        own = self.run_async(policy.resolve(USER, f"own:{made['id']}:claude-sonnet-4"))
        self.assertEqual((own.source, own.api_key, own.endpoint), ("own", KEY, "https://api.anthropic.com"))

    def test_resolve_removed_connection_raises(self):
        made = self.client.post("/api/models/connections", json=BODY).json()
        model_id = f"own:{made['id']}:claude-sonnet-4"
        with self.assertRaisesRegex(policy.ModelUnavailable, "removed"):
            self.run_async(policy.resolve(OTHER, model_id))  # someone else's connection
        self.client.delete(f"/api/models/connections/{made['id']}")
        for gone in (model_id, "nova:azure_openai:nope", "junk"):
            with self.subTest(gone=gone), self.assertRaises(policy.ModelUnavailable):
                self.run_async(policy.resolve(USER, gone))

    def test_resolve_refuses_blocked(self):
        self.block(blocked_models=[MINI])
        with self.assertRaisesRegex(policy.ModelUnavailable, "blocked"):
            self.run_async(policy.resolve(USER, MINI))


if __name__ == "__main__":
    unittest.main()
