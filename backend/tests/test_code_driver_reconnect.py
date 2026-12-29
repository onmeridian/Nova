"""The driver's reconnect loop: a crashed copy's stale presence must not make the driver quit."""

import asyncio
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from websockets.exceptions import ConnectionClosed
from websockets.frames import Close

from nova.code.driver import __main__ as driver_main


def closed(code):
    return ConnectionClosed(Close(code, ""), None)


class FakeConnect:
    """Each connect() runs the next scripted outcome: 'ok' then a close code the server sends."""

    def __init__(self, *codes):
        self.codes = list(codes)
        self.count = 0

    def __call__(self, url, **kwargs):
        code = self.codes.pop(0)
        self.count += 1

        class Ctx:
            async def __aenter__(self):
                if code != "ok-then-drop" and code != "ok":
                    raise closed(code)
                return object()

            async def __aexit__(self, *exc):
                return False

        return Ctx()


async def fake_serve(sock, session_id, workspace, state):
    raise closed(1006)  # the copy holding the driver crashed


class DriverReconnectTests(unittest.TestCase):
    def run_loop(self, connect, clock_values=None):
        times = iter(clock_values or [0.0] * 50)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(driver_main, "serve", fake_serve), redirect_stdout(out), redirect_stderr(err):
            code = asyncio.run(driver_main.run("ws://x", "cs_1", mock.Mock(root="w"), connect=connect,
                                               sleep=lambda s: asyncio.sleep(0), clock=lambda: next(times)))
        return code, out.getvalue(), err.getvalue()

    def test_4409_after_a_crash_is_retried_until_the_old_presence_expires(self):
        connect = FakeConnect("ok", 4409, 4409, 1008)
        code, out, _ = self.run_loop(connect)
        self.assertEqual(connect.count, 4)  # kept trying after 4409, stopped only on the refusal
        self.assertEqual(code, 1)
        self.assertIn("Waiting for the previous connection", out)

    def test_4409_on_first_connect_still_stops(self):
        code, _, err = self.run_loop(FakeConnect(4409))
        self.assertEqual(code, 1)
        self.assertIn("Another driver is already connected", err)

    def test_4409_that_outlasts_the_presence_window_stops(self):
        connect = FakeConnect("ok", 4409, 4409, 4409, 4409, 4409)
        code, _, err = self.run_loop(connect, clock_values=[0.0, 0.0, 10.0, 40.0, 40.0, 40.0])
        self.assertEqual(code, 1)
        self.assertIn("Another driver is already connected", err)
        self.assertEqual(connect.count, 5)  # gave up at 40 s, leaving the sixth connect unused


if __name__ == "__main__":
    unittest.main()
