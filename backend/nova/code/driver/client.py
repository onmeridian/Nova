"""The driver's side of the session socket: answer tool requests from the agent."""

from __future__ import annotations

import asyncio
import hashlib
import os
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from nova.code.driver.workspace import Workspace, WorkspaceError

PROTOCOL_VERSION = 1
# The server refuses frames over 1 MiB; keep results safely under it.
MAX_RESULT_BYTES = 900_000


class Socket(Protocol):
    async def send(self, text: str) -> None: ...
    async def recv(self) -> str: ...


@dataclass
class DriverState:
    """Survives reconnects, so a reconnect replays only what was missed."""
    last_seq: int = 0
    epoch: str | None = None  # the server's replay epoch; a new one means seq numbers started over
    running: dict = field(default_factory=dict)  # call_id -> Popen of a running command
    pending: set = field(default_factory=set)  # call_ids being handled, started or not
    cancelled: set = field(default_factory=set)  # stopped before their command had started


def _frame(session_id: str, kind: str, payload: dict[str, Any]) -> str:
    return json.dumps({"v": PROTOCOL_VERSION, "type": kind, "session_id": session_id, "payload": payload},
                      ensure_ascii=False)


OUTPUT_FLUSH_SECONDS = 0.1
OUTPUT_FLUSH_BYTES = 8192
WRITE_OPS = frozenset({"write_file", "edit_file"})
USER_CALL_PREFIX = "ui-"


class _OutputBatcher:
    """Collects a command's output on the event loop and sends it every 100 ms or 8 KB, in order."""

    def __init__(self, sock: Socket, session_id: str, call_id: Any, loop: asyncio.AbstractEventLoop) -> None:
        self.sock, self.session_id, self.call_id, self.loop = sock, session_id, call_id, loop
        self.parts: list[str] = []
        self.size = 0
        self.timer: asyncio.TimerHandle | None = None
        self.lock = asyncio.Lock()
        self.sends: list[asyncio.Task] = []

    def add_from_thread(self, text: str) -> None:
        self.loop.call_soon_threadsafe(self._add, text)

    def _add(self, text: str) -> None:
        self.parts.append(text)
        self.size += len(text)
        if self.size >= OUTPUT_FLUSH_BYTES:
            self.flush()
        elif self.timer is None:
            self.timer = self.loop.call_later(OUTPUT_FLUSH_SECONDS, self.flush)

    def flush(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        if not self.parts:
            return
        text, self.parts, self.size = "".join(self.parts), [], 0
        self.sends.append(asyncio.ensure_future(self._send(text)))

    async def _send(self, text: str) -> None:
        async with self.lock:  # asyncio locks are FIFO, so chunks go out in order
            await self.sock.send(_frame(self.session_id, "tool.output", {"call_id": self.call_id, "text": text}))

    async def close(self) -> None:
        await asyncio.sleep(0)  # let output callbacks queued before the result run first
        self.flush()
        if self.sends:
            await asyncio.gather(*self.sends)


async def _handle(sock: Socket, session_id: str, workspace: Workspace, payload: dict, state: DriverState) -> None:
    call_id = payload.get("call_id")
    op, args = payload.get("op"), payload.get("args") or {}
    batcher = _OutputBatcher(sock, session_id, call_id, asyncio.get_running_loop())

    def on_start(proc) -> None:
        state.running[call_id] = proc  # set first: a Stop now sees it, an earlier one is in `cancelled`
        if call_id in state.cancelled:
            workspace.kill(proc)

    try:
        data = await asyncio.to_thread(workspace.execute, str(op), args, batcher.add_from_thread, on_start)
        reply = {"call_id": call_id, "ok": True, "data": data}
    except WorkspaceError as err:
        reply = {"call_id": call_id, "ok": False, "error": {"code": err.code, "message": err.message}}
    except Exception as exc:  # report, never crash the driver
        reply = {"call_id": call_id, "ok": False, "error": {"code": "driver_error", "message": str(exc)[:500]}}
    state.running.pop(call_id, None)
    state.pending.discard(call_id)
    state.cancelled.discard(call_id)
    await batcher.close()
    if reply["ok"] and op in WRITE_OPS:
        await sock.send(_frame(session_id, "fs.event", {"paths": [reply["data"]["path"]], "op": "write"}))
    if reply["ok"] and op == "checkpoint.restore":
        paths = reply["data"]["restored"] + reply["data"]["deleted"]
        if paths:
            await sock.send(_frame(session_id, "fs.event", {"paths": paths, "op": "write"}))
    text = _frame(session_id, "tool.result", reply)
    if len(text.encode("utf-8")) > MAX_RESULT_BYTES:
        text = _frame(session_id, "tool.result", {"call_id": call_id, "ok": False, "error": {
            "code": "too_large", "message": "The result is too large to send; read a line range or narrow the search."}})
    await sock.send(text)


def _is_user_call(call_id: Any) -> bool:
    return isinstance(call_id, str) and call_id.startswith(USER_CALL_PREFIX)


async def _cancel(workspace: Workspace, state: DriverState, call_id: Any) -> None:
    """Kill the call's command, or mark it so it is killed as soon as it starts."""
    state.cancelled.add(call_id)
    proc = state.running.get(call_id)
    if proc is not None:
        await asyncio.to_thread(workspace.kill, proc)


async def serve(sock: Socket, session_id: str, workspace: Workspace, state: DriverState, on_attach=None) -> None:
    """Say hello, then answer tool requests until the socket closes (its recv raises)."""
    hello = {"last_seq": state.last_seq}
    if state.epoch:
        hello["epoch"] = state.epoch
    root = getattr(workspace, "root", None)
    if root is not None:  # which folder this is, without sending its path: one agent at a time per folder
        hello["folder"] = hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()[:32]
    await sock.send(_frame(session_id, "hello", hello))
    await asyncio.to_thread(workspace.sweep_checkpoints)  # undo copies older than 7 days
    tasks: set[asyncio.Task] = set()
    try:
        while True:
            message = json.loads(await sock.recv())
            if message.get("type") == "welcome":
                epoch = (message.get("payload") or {}).get("epoch")
                if epoch and epoch != state.epoch:
                    if state.epoch is not None:
                        state.last_seq = 0  # the server restarted or rewound: its seq numbers began again
                    state.epoch = epoch
                continue
            seq = message.get("seq")
            if isinstance(seq, int):
                if seq <= state.last_seq:
                    continue  # already handled before a reconnect
                state.last_seq = seq
            if message.get("type") == "driver.attach":  # the person opened another session on this folder
                payload = message.get("payload") or {}
                if on_attach and payload.get("session_id") and payload.get("token"):
                    on_attach(str(payload["session_id"]), str(payload["token"]))
            elif message.get("type") == "tool.request":
                state.pending.add((message.get("payload") or {}).get("call_id"))
                task = asyncio.create_task(_handle(sock, session_id, workspace, message.get("payload") or {}, state))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            elif message.get("type") == "run.cancel":  # Stop in the agent panel: the agent's commands only
                for call_id in list(state.pending):
                    if not _is_user_call(call_id):
                        await _cancel(workspace, state, call_id)
            elif message.get("type") == "tool.cancel":  # Ctrl+C in the terminal: exactly one command
                call_id = (message.get("payload") or {}).get("call_id")
                if call_id in state.pending:
                    await _cancel(workspace, state, call_id)
    finally:
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
