"""python -m nova.code.driver --server URL --session ID --token TOKEN --folder PATH

Connects one local folder to a Nova Code session so the agent can work in it.
The token comes from the "Connect a folder" card in /code (or NOVA_CODE_DRIVER_TOKEN).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from typing import Optional
from urllib.parse import urlencode

from nova.code.driver.client import DriverState, serve
from nova.code.driver.workspace import Workspace, WorkspaceError

REFUSED = 1008
DRIVER_ALREADY_CONNECTED = 4409
BACKOFF_SECONDS = (1, 2, 5, 10)
# After a copy of the backend crashes, its claim on the driver role lasts until its presence expires
# (15 s), so a reconnect in that window is told "another driver is connected". Keep trying that long.
STALE_PRESENCE_SECONDS = 25
ROOT_CHECK_SECONDS = 2  # a deleted or renamed folder is noticed this quickly


def ws_url(server: str, session_id: str, token: str) -> str:
    base = server.rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    return f"{base}/api/code/ws/{session_id}?" + urlencode({"role": "driver", "driver_token": token})


async def run(url: str, session_id: str, workspace: Workspace, *, connect=None, sleep=asyncio.sleep,
              clock=time.monotonic, on_attach=None) -> int:
    import websockets  # imported here so the tests and --help work without it

    connect = connect or websockets.connect
    state = DriverState()
    attempt = 0
    connected_before = False
    taken_since: Optional[float] = None
    while True:
        try:
            async with connect(url, max_size=2 ** 20, ping_interval=20) as sock:
                print(f"Connected. The agent can now work in {workspace.root}", flush=True)
                attempt, connected_before, taken_since = 0, True, None
                await serve(sock, session_id, workspace, state, **({"on_attach": on_attach} if on_attach else {}))
        except websockets.ConnectionClosed as closed:
            code = closed.rcvd.code if closed.rcvd else None
            if code == DRIVER_ALREADY_CONNECTED:
                now = clock()
                taken_since = now if taken_since is None else taken_since
                if not connected_before or now - taken_since > STALE_PRESENCE_SECONDS:
                    print("Another driver is already connected to this session. Stop it first.", file=sys.stderr)
                    return 1
                print("Waiting for the previous connection to time out…", flush=True)
                await sleep(BACKOFF_SECONDS[0])
                continue
            if code == REFUSED:
                print("The server refused this driver: the session has ended or the token expired. "
                      "Copy a new command from Nova Code.", file=sys.stderr)
                return 1
            print("Connection dropped; reconnecting…", flush=True)
        except OSError as exc:
            print(f"Can't reach the server ({exc}); retrying…", flush=True)
        await sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
        attempt += 1


async def drive(server: str, session_id: str, token: str, workspace: Workspace) -> int:
    """The session named on the command line, plus any others the person opens on this folder."""
    tasks: dict[str, asyncio.Task] = {}

    def attach(sid: str, sid_token: str) -> None:
        if sid not in tasks or tasks[sid].done():
            tasks[sid] = asyncio.create_task(
                run(ws_url(server, sid, sid_token), sid, workspace, on_attach=attach))

    attach(session_id, token)
    first = tasks[session_id]
    while pending := [t for t in tasks.values() if not t.done()]:
        if not workspace.root.is_dir():
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            print("The folder was deleted or moved. Open it again.", file=sys.stderr)
            return 1
        await asyncio.wait(pending, timeout=ROOT_CHECK_SECONDS, return_when=asyncio.FIRST_COMPLETED)
    return first.result()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nova.code.driver", description=__doc__.splitlines()[2])
    parser.add_argument("--server", required=True, help="Nova backend address, e.g. http://127.0.0.1:5050")
    parser.add_argument("--session", required=True, help="Nova Code session id (cs_…)")
    parser.add_argument("--token", default=os.getenv("NOVA_CODE_DRIVER_TOKEN"), help="Driver token from Nova Code")
    parser.add_argument("--folder", required=True, help="The project folder the agent may work in")
    args = parser.parse_args(argv)
    if not args.token:
        parser.error("--token is required (or set NOVA_CODE_DRIVER_TOKEN)")
    try:
        workspace = Workspace(args.folder)
    except (OSError, WorkspaceError):
        print(f"Can't open the folder {args.folder}: it doesn't exist or isn't a folder.", file=sys.stderr)
        return 2
    try:
        return asyncio.run(drive(args.server, args.session, args.token, workspace))
    except KeyboardInterrupt:
        print("Driver stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
