"""In-process session hub: owners, per-session sequence numbers, replay and live fan-out.

Each published event gets the next seq for its session and is kept in a
bounded buffer, so a client that reconnects with the last seq it saw gets
exactly what it missed. Events are addressed to the UI, the driver, or both.

This in-memory hub serves one backend process. RedisSessionHub (nova/code/redis_hub.py) has the same
interface for several copies; get_hub() picks one from REDIS_URL.
"""

from __future__ import annotations

import secrets
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal

from nova.code.protocol import Envelope, MessageType

REPLAY_BUFFER = 1000
REPLAY_BUFFER_BYTES = 8 * 1024 * 1024
MAX_SESSIONS_PER_OWNER = 20
SESSION_IDLE_TTL = timedelta(minutes=30)
HIDDEN_TURNS_NOTICE = "Earlier turns aren't shown ({n} hidden)"
ROLES = ("ui", "driver")
TARGETS = ("ui", "driver", "all")

Role = Literal["ui", "driver"]
Target = Literal["ui", "driver", "all"]
Mode = Literal["plan", "act"]


@dataclass
class CodeSession:
    id: str
    owner_id: str
    workspace: str
    mode: str
    created: datetime
    model: str = ""  # the session's Azure OpenAI deployment; "" means the default


class SessionLimitReached(Exception):
    """The owner already has the maximum number of open sessions."""


class RoleTaken(Exception):
    """An exclusive role (the driver) already has a live connection."""


@dataclass
class _State:
    session: CodeSession
    last_active: datetime
    seq: int = 0
    # Changes whenever the replay buffer is rebuilt (restore after a restart, rewind):
    # a client holding another epoch must drop what it has and take the replay from 0.
    epoch: str = field(default_factory=lambda: secrets.token_hex(6))
    epoch_start: int = 0  # the seq just before this epoch's first event
    buffer: deque = field(default_factory=deque)  # (target, envelope, size_bytes)
    buffer_bytes: int = 0
    subscribers: dict = field(default_factory=lambda: {role: {} for role in ROLES})


class SessionHub:
    shared = False  # everything lives in this process

    def __init__(
        self,
        *,
        max_per_owner: int = MAX_SESSIONS_PER_OWNER,
        idle_ttl: timedelta = SESSION_IDLE_TTL,
        buffer_events: int = REPLAY_BUFFER,
        buffer_bytes: int = REPLAY_BUFFER_BYTES,
    ) -> None:
        # Re-entrant: subscriber callbacks run under the lock (see publish).
        self._lock = threading.RLock()
        self._sessions: dict[str, _State] = {}
        self._next_sub = 0
        self._remove_listeners: list[Callable[[str], None]] = []
        self.max_per_owner = max_per_owner
        self.idle_ttl = idle_ttl
        self.buffer_events = buffer_events
        self.buffer_bytes = buffer_bytes
        self._turn_locks: dict[str, str] = {}

    # -- several-copies interface (trivial here: one process sees everything) ------------------
    def add_remote_listener(self, listener: Callable[[str, Envelope, "Role | None"], None]) -> None:
        """Entries published by other copies. There are none in one process."""

    def watch(self, session_id: str) -> Callable[[], None]:
        return lambda: None

    def try_lock_turn(self, session_id: str, turn_id: str) -> bool:
        with self._lock:
            if session_id in self._turn_locks:
                return False
            self._turn_locks[session_id] = turn_id
            return True

    def unlock_turn(self, session_id: str, turn_id: str) -> None:
        with self._lock:
            if self._turn_locks.get(session_id) == turn_id:
                del self._turn_locks[session_id]

    def turn_locked(self, session_id: str) -> bool:
        return session_id in self._turn_locks

    def create(self, owner_id: str, workspace: str, mode: Mode = "act", model: str = "") -> CodeSession:
        now = datetime.now(timezone.utc)
        session = CodeSession(
            id="cs_" + secrets.token_hex(12),
            owner_id=str(owner_id),
            workspace=workspace,
            mode=mode,
            created=now,
            model=model,
        )
        with self._lock:
            self.sweep(now=now)
            # one a folder driver merely serves (no page open) isn't a session the person has open
            owned = sum(1 for st in self._sessions.values() if st.session.owner_id == session.owner_id
                        and not (st.subscribers["driver"] and not st.subscribers["ui"]))
            if owned >= self.max_per_owner:
                raise SessionLimitReached(f"At most {self.max_per_owner} open sessions per user.")
            self._sessions[session.id] = _State(session, last_active=now)
        return session

    def restore(self, session: CodeSession, events: list[Envelope], hidden: int = 0) -> CodeSession:
        """Bring back a stored session under its own id (after a restart), its replay seeded with events.

        A session the hub still has is left as it is. The per-owner cap does not apply.
        """
        with self._lock:
            live = self._sessions.get(session.id)
            if live is not None:
                return live.session
            self._sessions[session.id] = _State(session, last_active=datetime.now(timezone.utc))
            self._seed(session.id, events, hidden)
        return session

    def reseed(self, session_id: str, events: list[Envelope], hidden: int = 0) -> str:
        """Replace the replay buffer (after a rewind). Seq keeps counting. Returns the new epoch."""
        with self._lock:
            state = self._sessions[session_id]
            state.buffer.clear()
            state.buffer_bytes = 0
            state.epoch = secrets.token_hex(6)
            self._seed(session_id, events, hidden)
            return state.epoch

    def _seed(self, session_id: str, events: list[Envelope], hidden: int) -> None:
        """Buffer events for the UI without delivering them live (callers hold the lock)."""
        state = self._sessions[session_id]
        state.epoch_start = state.seq
        if hidden:
            notice = Envelope(v=1, type=MessageType.SESSION_STATE, session_id=session_id,
                              payload={"notice": HIDDEN_TURNS_NOTICE.format(n=hidden)})
            events = [notice, *events]
        for env in events:
            state.seq += 1
            stamped = env.model_copy(update={"seq": state.seq, "session_id": session_id})
            size = len(stamped.model_dump_json())
            state.buffer.append(("ui", stamped, size))
            state.buffer_bytes += size
        while len(state.buffer) > 1 and (
            len(state.buffer) > self.buffer_events or state.buffer_bytes > self.buffer_bytes
        ):
            state.buffer_bytes -= state.buffer.popleft()[2]

    def epoch(self, session_id: str) -> str:
        with self._lock:
            state = self._sessions.get(session_id)
            return state.epoch if state else ""

    def sweep(self, *, now: datetime | None = None) -> int:
        """Drop sessions idle for longer than idle_ttl with nobody connected. Returns how many."""
        now = now or datetime.now(timezone.utc)
        with self._lock:
            stale = [
                sid for sid, st in self._sessions.items()
                if not any(st.subscribers[role] for role in ROLES) and now - st.last_active > self.idle_ttl
            ]
            for sid in stale:
                del self._sessions[sid]
        for sid in stale:
            for listener in list(self._remove_listeners):
                listener(sid)
        return len(stale)

    def remove(self, session_id: str) -> None:
        """Forget a session the person deleted."""
        with self._lock:
            self._sessions.pop(session_id, None)
            self._turn_locks.pop(session_id, None)
        for listener in list(self._remove_listeners):
            listener(session_id)

    def add_remove_listener(self, listener: Callable[[str], None]) -> None:
        """Called with the session id whenever sweep() drops a session."""
        self._remove_listeners.append(listener)

    def get(self, session_id: str, owner_id: str) -> CodeSession | None:
        state = self._sessions.get(session_id)
        if state is None or state.session.owner_id != str(owner_id):
            return None
        return state.session

    def publish(self, session_id: str, env: Envelope, *, to: Target, now: datetime | None = None,
                buffer: bool = True, origin: Role | None = None) -> Envelope:
        """Stamp the next seq and fan out. buffer=False: live subscribers only, never replayed."""
        if to not in TARGETS:
            raise ValueError(f"unknown target: {to}")
        with self._lock:
            state = self._sessions[session_id]
            state.seq += 1
            state.last_active = now or datetime.now(timezone.utc)
            stamped = env.model_copy(update={"seq": state.seq})
            if buffer:
                size = len(stamped.model_dump_json())
                state.buffer.append((to, stamped, size))
                state.buffer_bytes += size
            # Keep the newest event even if it alone is over the byte budget.
            while len(state.buffer) > 1 and (
                len(state.buffer) > self.buffer_events or state.buffer_bytes > self.buffer_bytes
            ):
                state.buffer_bytes -= state.buffer.popleft()[2]
            roles = ROLES if to == "all" else (to,)
            # Deliver under the lock so concurrent publishers reach every
            # subscriber in seq order. Callbacks must only hand off (the socket
            # route uses loop.call_soon_threadsafe), never block.
            for role in roles:
                for callback in list(state.subscribers[role].values()):
                    callback(stamped)
        return stamped

    def replay(self, session_id: str, after_seq: int, role: Role) -> tuple[list[Envelope], bool]:
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return [], False
            items = list(state.buffer)
        if not items:
            return [], False
        oldest = items[0][1].seq
        state_start = state.epoch_start
        truncated = after_seq < oldest - 1 and oldest - 1 > state_start
        events = [env for target, env, _ in items if env.seq > after_seq and target in (role, "all")]
        return events, truncated

    def subscribe(self, session_id: str, role: Role, callback: Callable[[Envelope], None], *,
                  exclusive: bool = False) -> Callable[[], None]:
        if role not in ROLES:
            raise ValueError(f"unknown role: {role}")
        with self._lock:
            state = self._sessions[session_id]
            if exclusive and state.subscribers[role]:
                raise RoleTaken(f"A {role} is already connected.")
            self._next_sub += 1
            key = self._next_sub
            state.subscribers[role][key] = callback

        def unsubscribe() -> None:
            with self._lock:
                current = self._sessions.get(session_id)
                if current is not None:
                    current.subscribers[role].pop(key, None)

        return unsubscribe

    def current_seq(self, session_id: str) -> int:
        with self._lock:
            state = self._sessions.get(session_id)
            return state.seq if state else 0

    def has_role(self, session_id: str, role: Role) -> bool:
        state = self._sessions.get(session_id)
        return bool(state and state.subscribers.get(role))


def get_hub():
    """The hub for this process: Redis-backed when REDIS_URL is set, else in-memory."""
    from nova.storage.redis import redis_enabled

    if redis_enabled():
        from nova.code.redis_hub import RedisSessionHub

        return RedisSessionHub()
    return SessionHub()


hub = get_hub()
