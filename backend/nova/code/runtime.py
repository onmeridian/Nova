"""Runs the coding agent for live sessions.

The session WebSocket hands every stored frame to on_event(). A user message
starts one agent run per session; tool calls go to the driver as
`tool.request` and come back as `tool.result`; edits and commands wait for an
`approval.decision`; `run.cancel` stops the run. Everything the agent does is
published to the UI through the session hub, so it is replayed on reconnect.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional
from uuid import uuid4

import redis

from nova.code.driver.workspace import DEFAULT_COMMAND_SECONDS, MAX_COMMAND_SECONDS
from nova.code import attachments, side
from nova.code import history as history_mod
from nova.code.models import as_model_id
from nova.code.agent import run_turn
from nova.code import connectors as connectors_mod
from nova.code import skills as skills_mod
from nova.code.skill_store import get_skill_store
from nova.code.tool_policy import CodeToolPolicy
from nova.tools.schemas import ExecutionContext
from nova.code.scratchbook import NOVA_TOOLS, Scratchbook
from nova.code.protocol import PROTOCOL_VERSION, Envelope, MessageType
from nova.code.sessions import REPLAY_BUFFER, REPLAY_BUFFER_BYTES, CodeSession, SessionHub
from nova.code import usage as usage_mod
from nova.code.store import SessionStore, TurnRecord, get_store
from nova.settings import settings
from nova.llm.context import ModelCallError, use_model
from nova.llm.policy import ModelUnavailable, model_for_request
from nova.llm.tool_calling import ToolCallingUnavailable, chat_streaming_with_fallback

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 20_000
MAX_HISTORY_MESSAGES = 200
TOOL_TIMEOUT_SECONDS = 150
APPROVAL_TIMEOUT_SECONDS = 30 * 60
CONNECTOR_APPROVAL_SECONDS = 15 * 60  # how long the broker's approval lasts
SKILLS_DOWN = "Your saved skills couldn't be read, so this message runs without them."
CONNECTORS_DOWN = "Connectors couldn't be loaded, so this message runs without them."


def driver_wait(op: str, args: dict, default: float) -> float:
    """How long to wait for the driver: a command gets its own limit, plus time to report back."""
    if op != "run_command":
        return default
    try:
        seconds = int(args.get("timeout_seconds") or DEFAULT_COMMAND_SECONDS)
    except (TypeError, ValueError):
        seconds = DEFAULT_COMMAND_SECONDS
    return max(default, min(seconds, MAX_COMMAND_SECONDS) + 30)


LLM = Callable[[list[dict], list[dict]], Awaitable[dict]]


REWIND_WHILE_RUNNING = "Stop the agent first"
REWIND_NEEDS_DRIVER = "Connect the folder to rewind its files"


COMMIT_PROMPT = ("Write a git commit message for this staged diff. First line: imperative summary, at most 72 "
                 "characters. Then, only if useful, a blank line and up to 5 short bullet lines. "
                 "Reply with the message only.")
COMMIT_FAILED = "Couldn't write a message. Try again."
MAX_SUBJECT_CHARS = 72
SESSION_NOTE_CHARS = 300
LIVE_UNAVAILABLE = "Live sessions are unavailable right now."


def limit_message(reason: str) -> str:
    """What the page shows when a limit ends a turn (or refuses a new one); "" for other reasons."""
    turn_limits = {"max_model_calls": (settings.NOVA_CODE_MAX_MODEL_CALLS, "model calls"),
                   "max_tool_calls": (settings.NOVA_CODE_MAX_TOOL_CALLS, "tool calls"),
                   "turn_tokens": (settings.NOVA_CODE_TURN_TOKENS, "tokens")}
    if reason in turn_limits:
        n, what = turn_limits[reason]
        return f"Stopped: this turn reached its limit of {n:,} {what}."
    if reason == "session_tokens":
        return f"Stopped: this session has used its {settings.NOVA_CODE_SESSION_TOKENS:,} tokens. Start a new session."
    if reason == "daily_tokens":
        return (f"Stopped: you've used today's {settings.NOVA_CODE_DAILY_TOKENS:,} tokens. "
                "The limit resets at 00:00 UTC.")
    if reason == "repeated_failure":
        return "This keeps failing, so I stopped. Tell me how to proceed."
    return ""
LOST_TURN = "The server running this turn restarted. Send your message again."
# Frames from another copy that this copy acts on (only for the turn it runs).
CONTROL_TYPES = (MessageType.TOOL_RESULT, MessageType.TOOL_OUTPUT, MessageType.APPROVAL_DECISION,
                 MessageType.RUN_CANCEL, MessageType.SESSION_STATE)


def clean_commit_message(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if not line.strip().startswith("```")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ""
    lines[0] = lines[0].strip()[:MAX_SUBJECT_CHARS]
    return "\n".join(lines).strip()


@dataclass
class _Turn:
    """The turn being run: what gets stored when it ends."""
    id: str
    index: int
    user_text: str
    mode: str
    started_at: datetime
    history_start: int
    events: list[dict] = field(default_factory=list)
    agent_calls: set = field(default_factory=set)  # call ids of the agent's own tool calls
    checkpoint_id: str | None = None
    tokens: int = 0
    files: list = field(default_factory=list)  # paths mentioned with @
    images: list = field(default_factory=list)  # ids of uploaded screenshots
    compact: bool = False  # /compact: summarize, don't run the agent
    summary: str = ""
    kept_from: int = 0


@dataclass
class _SessionRun:
    history: list[dict] = field(default_factory=list)
    task: Optional[asyncio.Task] = None
    calls: dict[str, asyncio.Future] = field(default_factory=dict)
    approvals: dict[str, asyncio.Future] = field(default_factory=dict)
    next_index: int = 0
    turn: Optional[_Turn] = None
    loop: Optional[asyncio.AbstractEventLoop] = None  # where this copy runs the session's turn
    unwatch: Optional[Callable[[], None]] = None


def _trim(history: list[dict]) -> None:
    """Keep the newest messages, starting at a user message so tool replies keep their calls."""
    if len(history) <= MAX_HISTORY_MESSAGES:
        return
    summary = history[:1] if history and history_mod.is_summary(history[0]) else []
    del history[: len(history) - MAX_HISTORY_MESSAGES + len(summary)]
    while history and history[0].get("role") != "user":
        history.pop(0)
    history[:0] = summary


def _close_open_calls(history: list[dict]) -> None:
    """Answer tool calls a Stop or error left open, so the model accepts the next request."""
    answered = {m.get("tool_call_id") for m in history if m.get("role") == "tool"}
    for message in list(history):
        for call in message.get("tool_calls") or []:
            if call["id"] not in answered:
                history.append({"role": "tool", "tool_call_id": call["id"],
                                "content": '{"ok": false, "error": {"code": "cancelled", "message": "Stopped by the user."}}'})
                answered.add(call["id"])


def _stored_envelope(session_id: str, event: dict) -> Envelope | None:
    """A stored turn event as an envelope; the store's own notices become session.state notices."""
    if event.get("type") == "notice":
        text = (event.get("payload") or {}).get("text", "")
        return Envelope(v=PROTOCOL_VERSION, type=MessageType.SESSION_STATE, session_id=session_id,
                        payload={"notice": text})
    try:
        return Envelope.model_validate({**event, "session_id": session_id, "seq": None})
    except ValueError:
        return None


def replay_events(session_id: str, turns: list[TurnRecord], *, max_events: int = REPLAY_BUFFER,
                  max_bytes: int = REPLAY_BUFFER_BYTES) -> tuple[list[Envelope], int]:
    """The stored turns' events for the replay buffer: the newest turns that fit, and how many didn't."""
    chosen: list[list[Envelope]] = []
    count = size = 0
    for turn in reversed(turns):
        envs = [e for e in (_stored_envelope(session_id, ev) for ev in turn.events) if e is not None]
        envs.append(Envelope(v=PROTOCOL_VERSION, type=MessageType.TURN_STORED, session_id=session_id,
                             turn_id=turn.id, payload={"turn_id": turn.id, "index": turn.index,
                                                       "has_checkpoint": bool(turn.checkpoint_id),
                                                       "stop_reason": turn.stop_reason}))
        turn_size = sum(len(e.model_dump_json()) for e in envs)
        if chosen and (count + len(envs) > max_events or size + turn_size > max_bytes):
            break
        chosen.append(envs)
        count += len(envs)
        size += turn_size
    hidden = len(turns) - len(chosen)
    return [e for envs in reversed(chosen) for e in envs], hidden


MAX_INSTRUCTIONS_BYTES = 20_480
DEFAULT_WINDOW = 128_000  # when no model catalog says otherwise


class _Done(Exception):
    """The turn needs no agent run (/compact)."""


class _Refused(Exception):
    """A message that can't be run; the text says why."""


async def _model_for(owner_id: str, stored: str):
    """The session's model, else the person's Nova Code default. None: nothing is configured."""
    return await model_for_request(owner_id, as_model_id(stored) or None, surface="code")


class SideRefused(RuntimeError):
    """A side question that isn't allowed to run; the message is safe to show."""


class SessionRuntime:
    async def _busy_sibling(self, sid: str, owner: str) -> str:
        """Another session on the same folder with an agent running: its name, else ""."""
        try:
            record = await self.store.get_session(sid, owner)
            if not record or not record.folder:
                return ""
            for other in await self.store.list_sessions(owner):
                if other.id != sid and other.folder == record.folder and self.hub.turn_locked(other.id):
                    return other.title or other.workspace
        except Exception:  # noqa: BLE001 - a failed check must not stop the person working
            logger.exception("Nova Code couldn't check the folder of %s", sid)
        return ""

    async def side_chat(self, session: CodeSession, question: str, history: list[dict]) -> dict:
        """A read-only question beside the session. Stores nothing and takes no turn lock."""
        sid, owner = session.id, session.owner_id
        usage = usage_mod.get_usage()
        turns = await self.store.list_turns(sid)
        model = await _model_for(owner, await self._stored_model(sid, owner, session.model))
        own = getattr(model, "source", "") == "own"
        if sum(t.tokens for t in turns) >= settings.NOVA_CODE_SESSION_TOKENS:
            raise SideRefused(limit_message("session_tokens"))
        if not own and usage.today(owner) >= settings.NOVA_CODE_DAILY_TOKENS:
            raise SideRefused(limit_message("daily_tokens"))
        spent = 0

        async def llm(messages, tools):
            nonlocal spent
            with use_model(model):
                reply = await self.llm(messages, tools, on_text=None)
            tokens = int(reply.get("total_tokens") or 0)
            spent += tokens
            if not own:
                usage.add(owner, tokens)
            return reply

        async def call_tool(op, args):
            return await self.call_driver(sid, op, args)

        # the driver may be connected to another copy: listen for its answers while asking
        state = self._state(sid)
        state.loop = asyncio.get_running_loop()
        unwatch = self.hub.watch(sid)
        self._sides[sid] = self._sides.get(sid, 0) + 1
        try:
            text = await side.answer(question, history, workspace=session.workspace, turns=turns, llm=llm,
                                     call_tool=call_tool)
        finally:
            self._sides[sid] -= 1
            if not self._sides[sid]:
                del self._sides[sid]
            unwatch()
        return {"answer": text, "tokens": spent}

    async def _stored_model(self, sid: str, owner: str, fallback: str) -> str:
        """The model can be changed on another copy of the server, so the store has the last word."""
        try:
            record = await self.store.get_session(sid, owner)
        except Exception:  # noqa: BLE001 - run with what this copy has
            logger.exception("Nova Code couldn't read the stored model of %s", sid)
            return fallback
        return record.model if record else fallback

    def __init__(self, hub: SessionHub, *, llm: LLM = chat_streaming_with_fallback,
                 tool_timeout: float = TOOL_TIMEOUT_SECONDS, approval_timeout: float = APPROVAL_TIMEOUT_SECONDS,
                 store: SessionStore | None = None, connectors=connectors_mod.available,
                 identity=connectors_mod.identity_for, connector_tools=connectors_mod.Toolset):
        self.hub = hub
        self.llm = llm
        self._store = store
        self.connectors, self.identity, self.connector_tools = connectors, identity, connector_tools
        self.skill_store = get_skill_store
        self.tool_timeout = tool_timeout
        self.approval_timeout = approval_timeout
        self._runs: dict[str, _SessionRun] = {}
        self._sides: dict[str, int] = {}  # side questions in progress
        hub.add_remove_listener(self.forget)
        hub.add_remote_listener(self.on_remote)

    def forget(self, session_id: str) -> None:
        """The hub dropped this session: stop its run and free its history."""
        state = self._runs.pop(session_id, None)
        if state and state.task and not state.task.done():
            state.task.cancel()

    def runs_here(self, session_id: str) -> bool:
        state = self._runs.get(session_id)
        return bool(state and state.task and not state.task.done())

    def hears_other_copies(self, session_id: str) -> bool:
        """Something here is waiting for this session's answers: a turn, or a side question."""
        return self.runs_here(session_id) or self._sides.get(session_id, 0) > 0

    def is_running(self, session_id: str) -> bool:
        """A turn (or rewind) runs on this copy or, with a shared hub, on another one."""
        return self.runs_here(session_id) or (self.hub.shared and self.hub.turn_locked(session_id))

    def check_lost_turn(self, session_id: str, *, last_running: bool) -> bool:
        """The page was told a turn runs, but no copy holds its lock (that copy died): tell the page. True if so."""
        if not last_running or self.runs_here(session_id) or not self.hub.try_lock_turn(session_id, "lost-check"):
            return False
        try:
            self._publish(session_id, "session.state", {"running": False})
            self._publish(session_id, "error", {"code": "turn_lost", "message": LOST_TURN}, buffer=False)
        finally:
            self.hub.unlock_turn(session_id, "lost-check")
        return True

    def load_history(self, session_id: str, turns: list[TurnRecord]) -> None:
        """Rebuild the model's conversation from stored turns (after a restart or a rewind)."""
        state = self._state(session_id)
        base = next((t for t in reversed(turns) if t.summary), None)  # the latest summary wins
        state.history = [dict(m) for turn in turns if base is None or turn.index >= base.kept_from
                         for m in turn.messages]
        if base is not None:
            state.history.insert(0, history_mod.summary_message(base.summary))
        _close_open_calls(state.history)
        _trim(state.history)
        state.next_index = max((t.index for t in turns), default=-1) + 1

    @property
    def store(self) -> SessionStore:
        return self._store or get_store()

    def _state(self, session_id: str) -> _SessionRun:
        return self._runs.setdefault(session_id, _SessionRun())

    def _publish(self, session_id: str, kind: str, payload: dict, *, to: str = "ui", turn_id: str | None = None,
                 buffer: bool = True) -> None:
        env = Envelope(v=PROTOCOL_VERSION, type=MessageType(kind), session_id=session_id,
                       turn_id=turn_id, payload=payload)
        try:
            stamped = self.hub.publish(session_id, env, to=to, buffer=buffer)
        except KeyError:
            return  # the session was swept; nobody is listening
        self._record(session_id, stamped, to)

    def _record(self, session_id: str, env: Envelope, to: str) -> None:
        """Keep what the page was shown during the current turn, to show it again after a restart."""
        state = self._runs.get(session_id)
        turn = state.turn if state else None
        if turn is None or to == "driver":
            return
        if env.turn_id == turn.id or env.type == MessageType.APPROVAL_DECISION or (
                env.type == MessageType.TOOL_OUTPUT and env.payload.get("call_id") in turn.agent_calls):
            turn.events.append(env.model_dump(mode="json"))

    # -- frames from the socket -------------------------------------------------
    def on_event(self, session: CodeSession, env: Envelope, role: str) -> None:
        sid, kind, payload = session.id, env.type, env.payload
        state = self._state(sid)
        if role == "ui" and kind == MessageType.USER_MESSAGE:
            text = payload.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_MESSAGE_CHARS:
                self._publish(sid, "error", {"code": "bad_message", "message": "Send between 1 and 20,000 characters."})
                return
            if (state.task is not None and not state.task.done()) or not self.hub.try_lock_turn(sid, env.id):
                self._publish(sid, "error", {"code": "run_in_progress",
                                             "message": "The agent is still working. Stop it or wait for it to finish."})
                return
            mode = payload.get("mode") if payload.get("mode") in ("plan", "act") else session.mode
            try:
                files, images = attachments.check_payload(payload)
            except ValueError as exc:
                self.hub.unlock_turn(sid, env.id)
                self._publish(sid, "error", {"code": "bad_message", "message": str(exc)})
                return
            with self._unlock_on_failure(state, sid, env.id):
                self._hold(state, sid)
                state.turn = _Turn(id=env.id, index=state.next_index, user_text=text.strip(), mode=mode,
                                   started_at=datetime.now(timezone.utc), history_start=len(state.history),
                                   events=[env.model_dump(mode="json")], files=files, images=images,
                                   compact=payload.get("compact") is True)
                state.task = asyncio.get_running_loop().create_task(
                    self._run(session, text.strip(), mode, env.id, auto_accept=payload.get("auto_accept") is True,
                              auto_run=mode == "act" and payload.get("auto_run") is True,
                              effort=str(payload.get("effort") or "")))
        elif role == "ui" and kind in (MessageType.CODE_REWIND_PLAN, MessageType.CODE_REWIND):
            turn_id = str(payload.get("turn_id", ""))
            if kind == MessageType.CODE_REWIND_PLAN:
                asyncio.get_running_loop().create_task(self._rewind_plan(session, turn_id))
            elif (state.task is not None and not state.task.done()) or not self.hub.try_lock_turn(sid, env.id):
                self._publish(sid, "code.rewound", {"turn_id": turn_id, "error": REWIND_WHILE_RUNNING}, buffer=False)
            else:
                include = [p for p in payload.get("include_changed") or [] if isinstance(p, str)]
                with self._unlock_on_failure(state, sid, env.id):
                    self._hold(state, sid)
                    state.task = asyncio.get_running_loop().create_task(self._rewind(session, turn_id, include, env.id))
        elif role == "ui" and kind == MessageType.CODE_COMMIT_SUGGEST:
            asyncio.get_running_loop().create_task(self._suggest_commit(sid, session.owner_id, session.model))  # works while the agent runs too
        else:
            self._control(sid, env, role)

    def _control(self, sid: str, env: Envelope, role: str | None) -> None:
        """Answers for a running turn: from a socket on this copy, or (on_remote) from another copy."""
        state = self._runs.get(sid)
        if state is None:
            return
        kind, payload = env.type, env.payload
        if role == "ui" and kind == MessageType.APPROVAL_DECISION:
            self._record(sid, env, "ui")
            future = state.approvals.get(str(payload.get("approval_id")))
            if future is not None and not future.done():
                future.set_result(payload.get("approved") is True)
        elif role == "ui" and kind == MessageType.RUN_CANCEL:
            self.cancel(sid)
        elif role == "driver" and kind == MessageType.TOOL_OUTPUT:
            self._record(sid, env, "ui")
        elif role == "driver" and kind == MessageType.TOOL_RESULT:
            future = state.calls.get(str(payload.get("call_id")))
            if future is not None and not future.done():
                future.set_result(payload)
        elif role is None and kind == MessageType.SESSION_STATE and payload.get("driver_connected") is False:
            if not self.hub.has_role(sid, "driver"):  # the driver left another copy: don't wait for it
                self.driver_left(sid)

    def on_remote(self, session_id: str, env: Envelope, origin: str | None) -> None:
        """An entry another copy published (called on a hub reader thread)."""
        if env.type not in CONTROL_TYPES:
            return
        state = self._runs.get(session_id)
        if state is None or state.loop is None or not self.hears_other_copies(session_id):
            return
        state.loop.call_soon_threadsafe(self._control, session_id, env, origin)

    def _hold(self, state: _SessionRun, sid: str) -> None:
        """This copy runs the session's next task: hear other copies' answers while it runs."""
        state.loop = asyncio.get_running_loop()
        if state.unwatch is None:
            state.unwatch = self.hub.watch(sid)

    @contextmanager
    def _unlock_on_failure(self, state: _SessionRun, sid: str, lock_id: str):
        """The turn lock is taken: if the task can't be started, give it back (else every copy says busy)."""
        try:
            yield
        except BaseException:
            state.turn = None
            with suppress(Exception):
                self._release(state, sid, lock_id)
            raise

    def _release(self, state: _SessionRun, sid: str, lock_id: str) -> None:
        if state.unwatch is not None:
            state.unwatch()
            state.unwatch = None
        self.hub.unlock_turn(sid, lock_id)

    def cancel(self, session_id: str) -> None:
        state = self._runs.get(session_id)
        if state and state.task and not state.task.done():
            state.task.cancel()

    def driver_left(self, session_id: str) -> None:
        state = self._runs.get(session_id)
        if not state:
            return
        for future in state.calls.values():
            if not future.done():
                future.set_result({"ok": False, "error": {"code": "driver_disconnected",
                                                          "message": "The folder's driver disconnected."}})

    # -- what the agent loop calls ---------------------------------------------
    async def call_driver(self, session_id: str, op: str, args: dict[str, Any], call_id: str | None = None) -> dict:
        if not self.hub.has_role(session_id, "driver"):
            return {"ok": False, "error": {"code": "workspace_driver_unavailable",
                                           "message": "No folder is connected. Ask the user to connect one."}}
        state = self._state(session_id)
        if not call_id or call_id in state.calls:
            call_id = uuid4().hex
        future = asyncio.get_running_loop().create_future()
        state.calls[call_id] = future
        try:
            self._publish(session_id, "tool.request", {"call_id": call_id, "op": op, "args": args}, to="driver")
            reply = await asyncio.wait_for(future, driver_wait(op, args, self.tool_timeout))
        except asyncio.TimeoutError:
            return {"ok": False, "error": {"code": "tool_timeout", "message": f"{op} took too long."}}
        finally:
            state.calls.pop(call_id, None)
        if reply.get("ok"):
            return {"ok": True, "data": reply.get("data") or {}}
        error = reply.get("error") if isinstance(reply.get("error"), dict) else {}
        return {"ok": False, "error": {"code": str(error.get("code", "tool_failed")),
                                       "message": str(error.get("message", "The tool failed."))}}

    async def ask_approval(self, session_id: str, turn_id: str, kind: str, details: dict,
                           timeout: float | None = None) -> bool | None:
        """True or False as answered; None when nobody answered in time."""
        state = self._state(session_id)
        approval_id = uuid4().hex
        future = asyncio.get_running_loop().create_future()
        state.approvals[approval_id] = future
        try:
            self._publish(session_id, "approval.request", {"approval_id": approval_id, "kind": kind, **details},
                          turn_id=turn_id)
            return await asyncio.wait_for(future, timeout if timeout is not None else self.approval_timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            state.approvals.pop(approval_id, None)

    async def _connector_tools(self, sid: str, owner: str, turn_id: str) -> tuple[Any, list[bool]]:
        """This turn's connector toolset (or None), and whether outside text is already in the session.
        Read from the store each turn: another copy of the server may have changed it."""
        try:
            record = await self.store.get_session(sid, owner)
        except Exception:  # noqa: BLE001 - not knowing means being careful
            logger.exception("Nova Code couldn't read the session %s", sid)
            self._publish(sid, "error", {"code": "connectors_unavailable", "message": CONNECTORS_DOWN}, turn_id=turn_id)
            return None, [True]
        outside = [bool(record and record.outside_content)]
        if not (record and record.connectors and settings.ENABLE_GOVERNED_TOOL_RUNTIME):
            return None, outside
        try:
            chosen = [c for c in await self.connectors(owner) if c.id in record.connectors]
            tenant, role = await self.identity(owner)
            context = ExecutionContext(user_id=owner, tenant_id=tenant, agent_id="nova-code", role=role,
                                       trace_id=turn_id[:200], agent_run_id=turn_id[:200], thread_id=sid)
            toolset = self.connector_tools(chosen, context, CodeToolPolicy(self.store),
                                           limit=settings.MCP_MAX_ACTIVE_TOOLS_PER_AGENT)
        except Exception:  # noqa: BLE001
            logger.exception("Nova Code couldn't load connectors for %s", sid)
            self._publish(sid, "error", {"code": "connectors_unavailable", "message": CONNECTORS_DOWN}, turn_id=turn_id)
            return None, outside

        async def answered() -> None:
            if outside[0]:
                return
            outside[0] = True  # first, so this turn is careful even if saving fails
            try:
                await self.store.mark_outside_content(sid, owner)
            except Exception:  # noqa: BLE001
                logger.exception("Nova Code couldn't mark %s as holding connector content", sid)

        toolset.on_answer = answered
        return toolset, outside

    async def _skills(self, sid: str, owner: str, turn_id: str, connected: bool) -> list:
        """The project's skills (when a folder is connected) and the person's own."""
        project = []
        if connected:
            project = await skills_mod.project_skills(lambda op, args: self.call_driver(sid, op, args))
        account = []
        try:
            account = [skills_mod.Skill(r["name"], r["description"], r["instructions"], "account")
                       for r in await self.skill_store().list(owner) if r.get("enabled")]
        except Exception:  # noqa: BLE001 - the project's skills still work
            logger.exception("Nova Code couldn't read saved skills")
            self._publish(sid, "error", {"code": "skills_unavailable", "message": SKILLS_DOWN}, turn_id=turn_id)
        return skills_mod.merge(project, account, skills_mod.library())

    async def _attached(self, sid: str, path: str, connected: bool) -> str:
        """One @file's text. The driver keeps its own rules (no secrets, nothing outside the folder)."""
        if not connected:
            raise _Refused("Connect the folder to attach files from it.")
        found = await self.call_driver(sid, "read_file", {"path": path})
        data = found.get("data") or {}
        if not found.get("ok"):
            raise _Refused(f"Couldn't attach {path}: {(found.get('error') or {}).get('message', 'it could not be read')}")
        if data.get("binary") or data.get("utf8") is False:
            raise _Refused(f"Couldn't attach {path}: it isn't a text file.")
        content = str(data.get("content", ""))
        if len(content.encode("utf-8")) > attachments.MAX_FILE_BYTES:
            raise _Refused(f"{path} is larger than 200 KB. Ask the agent to read the part you need instead.")
        return content

    async def _summarize(self, sid: str, owner: str, session: CodeSession, turn: _Turn, state: _SessionRun,
                         turns: list[TurnRecord], chosen: list, llm, content=None) -> None:
        """Replace older turns with a summary when asked, or past three quarters of the model's window."""
        if not turn.compact:
            if not chosen:
                chosen.append(await _model_for(owner, session.model))
            window = chosen[0].context_window if chosen[0] is not None else DEFAULT_WINDOW
            incoming = {"role": "user", "content": content or turn.user_text}
            if not history_mod.needs_compaction([*state.history, incoming], window):
                return
        compacted = await history_mod.compact(state.history, llm)
        if compacted is None:
            return
        whole = [t.index for t in turns if t.messages]
        kept = len(history_mod.turn_starts(compacted))
        if not whole or kept > len(whole):  # the store can't be matched to memory: don't record a wrong cut
            return
        turn.summary = compacted[0]["content"].removeprefix(history_mod.SUMMARY_PREFIX)
        turn.kept_from = whole[-kept]
        state.history[:] = compacted
        turn.history_start = len(state.history)
        self._publish(sid, "session.compacted", {"summary": turn.summary}, turn_id=turn.id)

    async def _instructions(self, sid: str) -> str:
        """NOVA.md at the folder's root, up to 20 KB; no file is fine."""
        found = await self.call_driver(sid, "read_file", {"path": "NOVA.md"})
        data = found.get("data") or {}
        if not found.get("ok") or data.get("binary"):
            return ""
        raw = str(data.get("content", "")).encode("utf-8")[:MAX_INSTRUCTIONS_BYTES]
        return raw.decode("utf-8", errors="ignore")

    async def _run(self, session: CodeSession, text: str, mode: str, turn_id: str, auto_accept: bool = False,
                   auto_run: bool = False, effort: str = "") -> None:
        sid = session.id
        state = self._state(sid)
        turn = state.turn
        try:
            await self._run_locked(session, text, mode, turn_id, state, turn, auto_accept, auto_run, effort)
        finally:
            self._release(state, sid, turn_id)

    async def _fresh_history(self, sid: str, state: _SessionRun) -> list[TurnRecord]:
        """With several copies the last turns may have run elsewhere (or been rewound): start from the store."""
        turns = await self.store.list_turns(sid)
        if self.hub.shared:
            self.load_history(sid, turns)
        return turns

    async def _run_locked(self, session: CodeSession, text: str, mode: str, turn_id: str, state: _SessionRun,
                          turn: _Turn, auto_accept: bool = False, auto_run: bool = False,
                          effort: str = "") -> None:
        sid, owner = session.id, session.owner_id
        reason, message = "error", ""
        usage = usage_mod.get_usage()
        try:
            turns = await self._fresh_history(sid, state)
        except Exception:  # noqa: BLE001 - run with what this copy has
            logger.exception("Nova Code couldn't read the stored turns of %s", sid)
            turns = []
        if self.hub.shared:
            turn.index, turn.history_start = state.next_index, len(state.history)
        session_before = sum(t.tokens for t in turns)
        session.model = await self._stored_model(sid, owner, session.model)
        chosen: list = []  # resolved once, then kept for the turn
        try:
            chosen.append(await _model_for(owner, session.model))
        except Exception:  # noqa: BLE001 - the first model call resolves again and says why
            pass
        # a person's own key isn't counted against Nova's daily limit
        own = bool(chosen and chosen[0] is not None and chosen[0].source == "own")
        refused = ("session_tokens" if session_before >= settings.NOVA_CODE_SESSION_TOKENS
                   else "daily_tokens" if not own and usage.today(owner) >= settings.NOVA_CODE_DAILY_TOKENS else None)
        busy = "" if refused else await self._busy_sibling(sid, owner)
        if refused or busy:  # no model call and no stored turn: just say why
            state.turn = None
            state.history = state.history[:turn.history_start]
            self._publish(sid, "error", {"code": "folder_busy", "message": f'The agent in "{busy}" is working in this '
                                         "folder. Wait for it or stop it."} if busy
                          else {"code": refused, "message": limit_message(refused)})
            return

        self._publish(sid, "session.state", {"running": True})

        async def llm(messages, tools, on_text=None):
            if not chosen:
                chosen.append(await _model_for(owner, session.model))
            if turn.images or any(isinstance(m.get("content"), list) for m in messages):
                messages = await asyncio.to_thread(
                    attachments.expand_images, messages, lambda image_id: attachments.load_image(owner, sid, image_id),
                    chosen[0] is None or chosen[0].supports_images)
            with use_model(chosen[0]):  # tool_calling reads the model from the context
                extra = {"effort": effort} if effort else {}
                reply = await self.llm(messages, tools, on_text=on_text, **extra)
            spent = int(reply.get("total_tokens") or 0)
            turn.tokens += spent
            if not own:
                usage.add(owner, spent)
            return reply

        def check_budget() -> str | None:
            if turn.tokens >= settings.NOVA_CODE_TURN_TOKENS:
                return "turn_tokens"
            if session_before + turn.tokens >= settings.NOVA_CODE_SESSION_TOKENS:
                return "session_tokens"
            if not own and usage.today(owner) >= settings.NOVA_CODE_DAILY_TOKENS:
                return "daily_tokens"
            return None

        book = Scratchbook(lambda op, args: self.call_driver(sid, op, args), llm)

        async def call_tool(op, args, call_id=None):
            if call_id:
                turn.agent_calls.add(call_id)
            if op in NOVA_TOOLS:  # answered here from .nova digests, using driver ops
                return await book.run(op, args)
            return await self.call_driver(sid, op, args, call_id)

        async def before_write(path: str) -> dict | None:
            first = turn.checkpoint_id is None
            if first:
                turn.checkpoint_id = "ck_" + secrets.token_hex(8)
            saved = await self.call_driver(sid, "checkpoint.save", {"checkpoint_id": turn.checkpoint_id, "path": path})
            if not saved.get("ok"):
                if first:
                    turn.checkpoint_id = None
                err = saved.get("error") or {}
                return {"ok": False, "error": {"code": err.get("code", "checkpoint_failed"),
                                               "message": f"Couldn't keep an undo copy of {path}, so it wasn't "
                                                          f"changed: {err.get('message', '')}".rstrip(": ")}}
            if first:  # a record of the turn, so its file changes can be undone even if the server stops now
                await self._save_turn(session, turn, state, "interrupted")
            return None

        async def after_write(path: str, sha256: str) -> None:
            await self.call_driver(sid, "checkpoint.note_after",
                                   {"checkpoint_id": turn.checkpoint_id, "path": path, "sha256": sha256})

        attached: list = []
        try:
            connected = self.hub.has_role(sid, "driver")
            scratch = await book.workspace_text() if connected else ""
            instructions = await self._instructions(sid) if connected else ""
            attached = [(path, await self._attached(sid, path, connected)) for path in turn.files]
            offered = [] if turn.compact else await self._skills(sid, owner, turn_id, connected)
            asked = skills_mod.invoked(text, offered)
            content = attachments.content_for(text, attached, turn.images)
            if attached:  # refuse now: once in the history, an oversized message would fail every later turn
                if not chosen:
                    chosen.append(await _model_for(owner, session.model))
                window = chosen[0].context_window if chosen[0] is not None else DEFAULT_WINDOW
                if history_mod.needs_compaction([{"role": "user", "content": content}], window):
                    raise _Refused("The attached files are too large for this model. Attach fewer or smaller "
                                   "files, or ask the agent to read the parts you need.")
            if turn.compact or len(history_mod.turn_starts(state.history)) > history_mod.KEEP_TURNS:
                await self._summarize(sid, owner, session, turn, state, turns, chosen, llm, content)
            if turn.compact:
                enough = len(history_mod.turn_starts(state.history)) > history_mod.KEEP_TURNS
                message = "" if turn.summary else (
                    "Couldn't summarize just now; the conversation is unchanged. Try again." if enough
                    else "There isn't enough earlier conversation to summarize yet.")
                reason = "completed" if turn.summary else "error"
                raise _Done()
            if turn.images:
                if not chosen:
                    chosen.append(await _model_for(owner, session.model))
                if chosen[0] is not None and not chosen[0].supports_images:
                    raise _Refused("This model can't read images. Pick one that can, or remove the image.")
            toolset, outside = await self._connector_tools(sid, owner, turn_id)

            async def ask(kind: str, details: dict):
                if kind != "connector":
                    return bool(await self.ask_approval(sid, turn_id, kind, details))
                answer = await self.ask_approval(sid, turn_id, kind, details, timeout=CONNECTOR_APPROVAL_SECONDS)
                return "expired" if answer is None else "approved" if answer else "rejected"

            reason = await run_turn(
                history=state.history, user_text=content, mode=mode, workspace=session.workspace, llm=llm,
                call_tool=call_tool,
                ask_approval=ask, toolset=toolset, outside=lambda: outside[0], skills=offered, run_skill=asked,
                emit=lambda kind, payload: self._publish(sid, kind, payload, turn_id=turn_id),
                before_write=before_write, after_write=after_write, scratchbook=scratch,
                instructions=instructions, auto_accept=auto_accept, auto_run=auto_run,
                max_model_calls=settings.NOVA_CODE_MAX_MODEL_CALLS, max_tool_calls=settings.NOVA_CODE_MAX_TOOL_CALLS,
                token_budget=settings.NOVA_CODE_TURN_TOKENS, check_budget=check_budget,
            )
            message = limit_message(reason)
        except _Done:
            pass
        except asyncio.CancelledError:
            reason = "cancelled"
        except redis.RedisError:
            logger.exception("Nova Code lost Redis during a turn for %s", sid)
            message = LIVE_UNAVAILABLE
        except (ToolCallingUnavailable, ModelUnavailable, ModelCallError, _Refused) as exc:
            message = str(exc)
        except RuntimeError as exc:
            message = f"The model call failed: {exc}"
        except Exception:
            logger.exception("Nova Code run failed for %s", sid)
            message = "Something went wrong in the agent. Try again."
        finally:
            _close_open_calls(state.history)
            if (attached or turn.images) and reason == "error" and not any(
                    m.get("role") == "assistant" for m in state.history[turn.history_start:]):
                del state.history[turn.history_start:]  # the model never took it: don't send it again
            turn_messages = [dict(m) for m in state.history[turn.history_start:]]
            _trim(state.history)
        payload = {"reason": reason, "message": message} if message else {"reason": reason}
        self._publish(sid, "session.state", {"running": False})
        self._publish(sid, "run.done", payload, turn_id=turn_id)
        state.turn = None
        state.next_index = turn.index + 1
        await self._save_turn(session, turn, state, reason, turn_messages)
        self._publish(sid, "turn.stored", {"turn_id": turn.id, "index": turn.index,
                                           "has_checkpoint": bool(turn.checkpoint_id), "stop_reason": reason,
                                           "tokens": turn.tokens},
                      turn_id=turn.id)  # buffered: a reloaded page still offers Rewind on this turn
        try:  # live only: a replayed "today" figure would be out of date
            self._publish(sid, "usage", {"turn_id": turn.id, "turn_tokens": turn.tokens,
                                         "session_tokens": session_before + turn.tokens,
                                         "today_tokens": usage.today(owner),
                                         "daily_limit": settings.NOVA_CODE_DAILY_TOKENS}, buffer=False)
        except redis.RedisError:
            logger.warning("Nova Code couldn't read today's usage for %s", sid)
        if self.hub.has_role(sid, "driver"):
            answer = next((m.get("content") or "" for m in reversed(turn_messages)
                           if m.get("role") == "assistant" and m.get("content")), "")
            line = f"{datetime.now().strftime('%H:%M')} asked: {' '.join(text.split())[:SESSION_NOTE_CHARS]} | " \
                   f"answer: {' '.join(str(answer).split())[:SESSION_NOTE_CHARS]}"
            asyncio.create_task(self._session_note(sid, line))

    async def _session_note(self, sid: str, line: str) -> None:
        try:
            await self.call_driver(sid, "nova.session_note", {"session_id": sid, "line": line})
        except Exception:  # noqa: BLE001 - a lost note must never break a turn
            logger.exception("Nova Code could not write a session note for %s", sid)

    async def _save_turn(self, session: CodeSession, turn: _Turn, state: _SessionRun, stop_reason: str,
                         messages: list[dict] | None = None) -> None:
        if messages is None:
            messages = [dict(m) for m in state.history[turn.history_start:]]
        record = TurnRecord(id=turn.id, session_id=session.id, owner_id=session.owner_id, index=turn.index,
                            user_text=turn.user_text, mode=turn.mode, messages=messages, events=list(turn.events),
                            stop_reason=stop_reason, tokens=turn.tokens, checkpoint_id=turn.checkpoint_id,
                            started_at=turn.started_at, summary=turn.summary, kept_from=turn.kept_from,
                            ended_at=None if stop_reason == "interrupted" else datetime.now(timezone.utc))
        try:
            await self.store.save_turn(record)
        except Exception:  # noqa: BLE001 - storing must never break the run
            logger.exception("Nova Code could not store turn %s", turn.id)

    # -- rewind -------------------------------------------------------------------
    async def _rewind_range(self, session_id: str, turn_id: str) -> tuple[list[TurnRecord], TurnRecord | None]:
        turns = await self.store.list_turns(session_id)
        target = next((t for t in turns if t.id == turn_id), None)
        return turns, target

    async def _suggest_commit(self, sid: str, owner_id: str = "", model: str = "") -> None:
        """A commit message for the staged diff, answered to the page only (never replayed)."""
        def answer(payload: dict) -> None:
            self._publish(sid, "code.commit.suggestion", payload, buffer=False)

        if not self.hub.has_role(sid, "driver"):
            return answer({"error": "Connect the folder first."})
        diff = await self.call_driver(sid, "git.diff", {"staged": True})
        if not diff.get("ok"):
            return answer({"error": (diff.get("error") or {}).get("message", "Couldn't read the staged changes.")})
        text = str((diff.get("data") or {}).get("diff", ""))
        if not text.strip():
            return answer({"error": "Nothing is staged to commit."})
        messages = [{"role": "system", "content": COMMIT_PROMPT}, {"role": "user", "content": text}]
        try:
            chosen = await _model_for(owner_id, await self._stored_model(sid, owner_id, model))
            with use_model(chosen):
                reply = await self.llm(messages, [], on_text=lambda _piece: None)
            if owner_id and getattr(chosen, "source", "") != "own":
                usage_mod.get_usage().add(owner_id, int(reply.get("total_tokens") or 0))
        except (ModelUnavailable, ModelCallError) as exc:
            return answer({"error": str(exc)})
        except Exception:  # noqa: BLE001 - the page must always hear back
            logger.exception("Commit message suggestion failed")
            return answer({"error": COMMIT_FAILED})
        message = clean_commit_message(str(reply.get("content") or ""))
        return answer({"text": message} if message else {"error": COMMIT_FAILED})

    async def _rewind_plan(self, session: CodeSession, turn_id: str) -> None:
        sid = session.id
        turns, target = await self._rewind_range(sid, turn_id)
        result: dict[str, Any] = {"turn_id": turn_id, "restore": [], "delete": [], "changed_since": [],
                                  "has_files": False}
        if target is None:
            result["error"] = "That turn can't be rewound any more."
        else:
            ids = [t.checkpoint_id for t in turns if t.index >= target.index and t.checkpoint_id]
            result["has_files"] = bool(ids)
            if ids and not self.hub.has_role(sid, "driver"):
                result["error"] = REWIND_NEEDS_DRIVER
            elif ids:
                plan = await self.call_driver(sid, "checkpoint.plan", {"checkpoint_ids": ids})
                if plan.get("ok"):
                    result.update({k: plan["data"].get(k, []) for k in ("restore", "delete", "changed_since")})
                else:
                    result["error"] = (plan.get("error") or {}).get("message", "The folder couldn't list the files.")
        self._publish(sid, "code.rewind.plan.result", result, buffer=False)

    async def _rewind(self, session: CodeSession, turn_id: str, include_changed: list[str],
                      lock_id: str = "") -> None:
        state = self._state(session.id)
        try:
            await self._fresh_history(session.id, state)
            await self._rewind_locked(session, turn_id, include_changed)
        finally:
            self._release(state, session.id, lock_id)

    async def _rewind_locked(self, session: CodeSession, turn_id: str, include_changed: list[str]) -> None:
        sid = session.id
        done: dict[str, Any] = {"turn_id": turn_id, "restored": [], "deleted": [], "skipped": [], "failed": []}
        try:
            busy = await self._busy_sibling(sid, session.owner_id)
            if busy:
                done["error"] = f'The agent in "{busy}" is working in this folder. Wait for it or stop it.'
                return
            turns, target = await self._rewind_range(sid, turn_id)
            if target is None:
                done["error"] = "That turn can't be rewound any more."
                return
            ids = [t.checkpoint_id for t in turns if t.index >= target.index and t.checkpoint_id]
            if ids:
                if not self.hub.has_role(sid, "driver"):
                    done["error"] = REWIND_NEEDS_DRIVER
                    return
                restored = await self.call_driver(sid, "checkpoint.restore",
                                                  {"checkpoint_ids": ids, "include_changed": include_changed})
                if not restored.get("ok"):
                    done["error"] = (restored.get("error") or {}).get("message", "The files couldn't be restored.")
                    return
                done.update({k: restored["data"].get(k, []) for k in ("restored", "deleted", "skipped", "failed")})
                if done["failed"]:
                    return  # nothing else changes, so the user can fix the file and try again
            # Every ticked file is back: now forget the turns and their undo copies.
            await self.store.delete_turns_from(sid, target.index)
            remaining = [t for t in turns if t.index < target.index]
            self.load_history(sid, remaining)
            if ids:
                await self.call_driver(sid, "checkpoint.drop", {"checkpoint_ids": ids})
            events, hidden = replay_events(sid, remaining, max_events=self.hub.buffer_events,
                                           max_bytes=self.hub.buffer_bytes)
            self.hub.reseed(sid, events, hidden)
            done["user_text"] = target.user_text
        except KeyError:
            return  # the session was swept meanwhile
        except asyncio.CancelledError:
            done["error"] = "The rewind was stopped. Check the files and try again."
            raise
        except Exception:  # noqa: BLE001 - the page must always hear back
            logger.exception("Nova Code rewind failed for %s", sid)
            done["error"] = "The rewind failed. Try again."
        finally:
            if "error" in done or done["failed"] or "user_text" in done:
                self._publish(sid, "code.rewound", done, buffer=False)
