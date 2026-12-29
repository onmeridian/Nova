"""One-time code sign-in for the desktop app."""

import asyncio
import base64
import hashlib
import unittest
from unittest import mock

from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nova.api.routes import auth as auth_routes
from nova.auth import desktop, service
from nova.auth.dependencies import get_current_user

VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
USER = {"_id": ObjectId(), "email": "a@b.co", "name": "A", "password": service.hash_password("pw"), "token_version": 3}


class Users:
    def __init__(self, user):
        self.user = user

    async def find_one(self, query):
        return self.user


class CodeStoreTests(unittest.TestCase):
    def setUp(self):
        self.patch = mock.patch.object(desktop, "redis_enabled", lambda: False)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def run_(self, coro):
        return asyncio.run(coro)

    def test_a_code_works_once(self):
        code = self.run_(desktop.create_code("u1", CHALLENGE))
        self.assertEqual(self.run_(desktop.redeem(code, VERIFIER)), "u1")
        self.assertIsNone(self.run_(desktop.redeem(code, VERIFIER)))

    def test_a_wrong_verifier_spends_the_code(self):
        code = self.run_(desktop.create_code("u1", CHALLENGE))
        self.assertIsNone(self.run_(desktop.redeem(code, "w" * 64)))
        self.assertIsNone(self.run_(desktop.redeem(code, VERIFIER)))

    def test_a_code_expires_after_two_minutes(self):
        with mock.patch.object(desktop, "_now", lambda: 1000.0):
            code = self.run_(desktop.create_code("u1", CHALLENGE))
        with mock.patch.object(desktop, "_now", lambda: 1121.0):
            self.assertIsNone(self.run_(desktop.redeem(code, VERIFIER)))


class EndpointTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(auth_routes.router)
        self.app = app
        self.client = TestClient(app)
        for target, value in ((desktop, ("redis_enabled", lambda: False)),
                              (auth_routes, ("get_users_collection", lambda: Users(USER))),
                              (auth_routes, ("enforce_rate_limit", lambda **kw: None))):
            patch = mock.patch.object(target, value[0], value[1])
            patch.start()
            self.addCleanup(patch.stop)

    def code(self):
        self.app.dependency_overrides[get_current_user] = lambda: USER
        response = self.client.post("/api/auth/desktop/code", json={"challenge": CHALLENGE})
        self.app.dependency_overrides.clear()
        self.assertEqual(response.json()["expires_in"], 120)
        return response.json()["code"]

    def test_the_code_endpoint_needs_sign_in(self):
        self.assertIn(self.client.post("/api/auth/desktop/code", json={"challenge": CHALLENGE}).status_code, (401, 403))

    def test_a_code_is_exchanged_for_tokens(self):
        response = self.client.post("/api/auth/desktop/token", json={"code": self.code(), "verifier": VERIFIER})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["access_token"] and response.json()["refresh_token"])

    def test_a_bad_code_or_deleted_user_is_refused(self):
        self.assertEqual(self.client.post("/api/auth/desktop/token", json={"code": "nope", "verifier": VERIFIER}).status_code, 401)
        code = self.code()
        with mock.patch.object(auth_routes, "get_users_collection", lambda: Users(None)):
            self.assertEqual(self.client.post("/api/auth/desktop/token", json={"code": code, "verifier": VERIFIER}).status_code, 401)

    def test_tokens_carry_the_same_claims_as_password_sign_in(self):
        import jwt
        with mock.patch.object(service, "get_users_collection", lambda: Users(USER)):
            password = asyncio.run(service.authenticate_user("a@b.co", "pw"))["access_token"]
        def claims(token):
            decoded = jwt.decode(token, options={"verify_signature": False})
            return {k: v for k, v in decoded.items() if k not in ("exp", "iat", "jti")}

        self.assertEqual(claims(service.issue_tokens(USER)["access_token"]), claims(password))


if __name__ == "__main__":
    unittest.main()
