import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt

from nova.code.driver_tokens import DRIVER_TOKEN_TTL, issue_driver_token, verify_driver_token
from nova.settings import settings

SECRET = "driver-token-tests-secret-at-least-32-bytes"


class DriverTokenTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(settings, "JWT_SECRET", SECRET)
        p.start()
        self.addCleanup(p.stop)

    def test_round_trip_gives_the_owner(self):
        token = issue_driver_token("cs_a", "user-1")
        self.assertEqual(verify_driver_token(token, "cs_a"), "user-1")

    def test_lasts_twelve_hours(self):
        self.assertEqual(DRIVER_TOKEN_TTL, timedelta(hours=12))

    def test_other_session_is_refused(self):
        self.assertIsNone(verify_driver_token(issue_driver_token("cs_a", "user-1"), "cs_b"))

    def test_expired_is_refused(self):
        token = jwt.encode({"typ": "nova_code_driver", "sid": "cs_a", "sub": "user-1",
                            "exp": datetime.now(timezone.utc) - timedelta(seconds=1)}, SECRET, algorithm="HS256")
        self.assertIsNone(verify_driver_token(token, "cs_a"))

    def test_a_sign_in_token_is_not_a_driver_token(self):
        access = jwt.encode({"sub": "user-1", "type": "access", "sid": "cs_a",
                             "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}, SECRET, algorithm="HS256")
        self.assertIsNone(verify_driver_token(access, "cs_a"))

    def test_garbage_is_refused(self):
        self.assertIsNone(verify_driver_token("not-a-token", "cs_a"))
        self.assertIsNone(verify_driver_token("", "cs_a"))


if __name__ == "__main__":
    unittest.main()
