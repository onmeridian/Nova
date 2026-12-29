"""Redis-backed session hub: SessionHub's interface, shared by several backend copies.

Per session (keys under `{prefix}s:{sid}:`, all with a TTL):
  seq      INCR counter            stream   every published entry, read live by each copy
  replay   what a reconnecting client gets (1,000 events / 8 MB, newest kept)
  rbytes   size of `replay`        epoch / estart   replay epoch and the seq just before it
  meta     owner, workspace, mode, created, model
  conn     connection id -> role   driver   the one driver's connection id
  turn     the turn lock           active   set for 30 min after any activity (the open-session cap)
Per connection `{prefix}c:{conn}` lives `presence_ttl` seconds and is refreshed by a heartbeat, so a
copy that dies loses its connections within that time.

Delivery is by one reader thread per session this copy has sockets for or watches: it reads the
stream and hands entries to local subscribers by target, and entries published by other copies to
the remote listeners (the runtime uses them for tool results, approvals and Stop).
"""

from __future__ import annotations

import logging
import secrets
import threading
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Callable

import redis

from nova.code.protocol import Envelope, MessageType
from nova.code.sessions import (
    HIDDEN_TURNS_NOTICE,
    MAX_SESSIONS_PER_OWNER,
    REPLAY_BUFFER,
    REPLAY_BUFFER_BYTES,
    ROLES,
    SESSION_IDLE_TTL,
    TARGETS,
    CodeSession,
    Mode,
    Role,
    RoleTaken,
    SessionLimitReached,
    Target,
)
from nova.storage.redis import get_redis, make_client

logger = logging.getLogger(__name__)

KEY_TTL_SECONDS = 24 * 3600
# Readers start at the newest entry and take up to 200 a call, so the stream needs only what a reader
# may lag behind; the replay list keeps history. (Trimming by time needs Redis 6.2; Azure Cache has 6.0.)
STREAM_MAXLEN = 256
SESSION_KEYS = ("seq", "stream", "replay", "rbytes", "active", "epoch", "estart", "meta")

# Replay items are "seq\nto\nsize\njson" (the JSON never holds a raw newline).
_TRIM = r"""
local function trim(replay, rbytes, max_events, max_bytes)
  local bytes = tonumber(redis.call('GET', rbytes) or '0')
  local len = redis.call('LLEN', replay)
  while len > 1 and (len > max_events or bytes > max_bytes) do
    local old = redis.call('LPOP', replay)
    local size = tonumber(string.match(old, '^[^\n]*\n[^\n]*\n([^\n]*)\n'))
    bytes = redis.call('DECRBY', rbytes, size)
    len = len - 1
  end
end
local function touch(keys, ttl, active, idle_ms)
  for _, key in ipairs(keys) do redis.call('EXPIRE', key, ttl) end
  redis.call('SET', active, '1', 'PX', idle_ms)
end
"""

# KEYS seq stream replay rbytes active epoch estart meta
# ARGV to env buffer copy origin size max_events max_bytes ttl idle_ms maxlen
_PUBLISH = _TRIM + r"""
if redis.call('EXISTS', KEYS[6]) == 0 then return -1 end
local seq = redis.call('INCR', KEYS[1])
redis.call('XADD', KEYS[2], 'MAXLEN', '~', ARGV[11], '*',
           'seq', seq, 'to', ARGV[1], 'env', ARGV[2], 'copy', ARGV[4], 'origin', ARGV[5])
if ARGV[3] == '1' then
  redis.call('RPUSH', KEYS[3], seq .. '\n' .. ARGV[1] .. '\n' .. ARGV[6] .. '\n' .. ARGV[2])
  redis.call('INCRBY', KEYS[4], tonumber(ARGV[6]))
  trim(KEYS[3], KEYS[4], tonumber(ARGV[7]), tonumber(ARGV[8]))
end
touch(KEYS, tonumber(ARGV[9]), KEYS[5], tonumber(ARGV[10]))
return seq
"""

# KEYS seq stream replay rbytes active epoch estart meta
# ARGV mode(restore|reseed) epoch max_events max_bytes ttl idle_ms env...
_SEED = _TRIM + r"""
if ARGV[1] == 'restore' and redis.call('EXISTS', KEYS[6]) == 1 then return 0 end
if redis.call('EXISTS', KEYS[1]) == 0 then
  -- Redis lost this session (or never had it): start numbering above any seq an open page has seen
  -- (milliseconds since 1970), so pages that skip seq <= what they saw still show new events.
  -- 13 digits: Redis's Lua prints numbers with 14 significant digits, so seq must stay below 1e14.
  local t = redis.call('TIME')
  redis.call('SET', KEYS[1], t[1] .. string.format('%03d', math.floor(tonumber(t[2]) / 1000)))
end
redis.call('DEL', KEYS[3])
redis.call('SET', KEYS[4], 0)
redis.call('SET', KEYS[7], tonumber(redis.call('GET', KEYS[1]) or '0'))
redis.call('SET', KEYS[6], ARGV[2])
for i = 7, #ARGV do
  local seq = redis.call('INCR', KEYS[1])
  local size = string.len(ARGV[i]) + 12
  redis.call('RPUSH', KEYS[3], seq .. '\nui\n' .. size .. '\n' .. ARGV[i])
  redis.call('INCRBY', KEYS[4], size)
end
trim(KEYS[3], KEYS[4], tonumber(ARGV[3]), tonumber(ARGV[4]))
touch(KEYS, tonumber(ARGV[5]), KEYS[5], tonumber(ARGV[6]))
return 1
"""

_DEL_IF = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0"
_PEXPIRE_IF = ("if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('PEXPIRE', KEYS[1], ARGV[2]) "
               "end return 0")


class RedisSessionHub:
    shared = True

    def __init__(
        self,
        *,
        prefix: str = "novacode:",
        url: str | None = None,
        max_per_owner: int = MAX_SESSIONS_PER_OWNER,
        idle_ttl: timedelta = SESSION_IDLE_TTL,
        buffer_events: int = REPLAY_BUFFER,
        buffer_bytes: int = REPLAY_BUFFER_BYTES,
        presence_ttl: float = 15,
        heartbeat: float = 5,
        lock_ms: int = 30_000,
    ) -> None:
        self.prefix = prefix
        self.redis = (make_client(url)
                      if url else get_redis())
        self.max_per_owner = max_per_owner
        self.idle_ttl = idle_ttl
        self.buffer_events = buffer_events
        self.buffer_bytes = buffer_bytes
        self.presence_ms = int(presence_ttl * 1000)
        self.heartbeat = heartbeat
        self.lock_ms = lock_ms
        self.copy_id = uuid.uuid4().hex[:12]
        self._publish_script = self.redis.register_script(_PUBLISH)
        self._seed_script = self.redis.register_script(_SEED)
        self._del_if = self.redis.register_script(_DEL_IF)
        self._pexpire_if = self.redis.register_script(_PEXPIRE_IF)
        self._mu = threading.RLock()
        self._sessions: dict[str, CodeSession] = {}
        self._last_active: dict[str, datetime] = {}
        self._subs: dict[str, dict[str, dict[int, Callable]]] = {}
        self._conns: dict[str, tuple[str, str, bool]] = {}  # conn -> (sid, role, exclusive)
        self._watchers: dict[str, int] = defaultdict(int)
        self._readers: dict[str, threading.Event] = {}
        self._locks: dict[str, str] = {}  # sid -> lock value held by this copy
        self._remote: list[Callable] = []
        self._remove_listeners: list[Callable[[str], None]] = []
        self._next_sub = 0
        self._closed = threading.Event()
        self._beat = threading.Thread(target=self._heartbeat, name="novacode-hub-heartbeat", daemon=True)
        self._beat.start()

    # -- keys -------------------------------------------------------------------------------
    def _k(self, sid: str, name: str) -> str:
        return f"{self.prefix}s:{sid}:{name}"

    def _keys(self, sid: str) -> list[str]:
        return [self._k(sid, name) for name in SESSION_KEYS]

    def _conn_key(self, conn: str) -> str:
        return f"{self.prefix}c:{conn}"

    def _open_key(self, owner: str) -> str:
        return f"{self.prefix}u:{owner}:open"

    @property
    def _idle_ms(self) -> int:
        return max(1, int(self.idle_ttl.total_seconds() * 1000))

    # -- sessions ---------------------------------------------------------------------------
    def create(self, owner_id: str, workspace: str, mode: Mode = "act", model: str = "") -> CodeSession:
        now = datetime.now(timezone.utc)
        session = CodeSession(id="cs_" + secrets.token_hex(12), owner_id=str(owner_id), workspace=workspace,
                              mode=mode, created=now, model=model)
        open_key = self._open_key(session.owner_id)
        members = list(self.redis.smembers(open_key))
        if members:
            pipe = self.redis.pipeline()
            for sid in members:
                pipe.exists(self._k(sid, "active"))
            alive = pipe.execute()
            dead = [sid for sid, live in zip(members, alive, strict=True) if not live]
            if dead:
                self.redis.srem(open_key, *dead)
            held = sum(1 for sid, live in zip(members, alive, strict=True)
                       if live and self.has_role(sid, "driver") and not self.has_role(sid, "ui"))
            if len(members) - len(dead) - held >= self.max_per_owner:
                raise SessionLimitReached(f"At most {self.max_per_owner} open sessions per user.")
        self._seed(session.id, [], mode="reseed")
        self._save_meta(session)
        pipe = self.redis.pipeline()
        pipe.sadd(open_key, session.id)
        pipe.expire(open_key, KEY_TTL_SECONDS)
        pipe.execute()
        self._cache(session)
        return session

    def _save_meta(self, session: CodeSession) -> None:
        meta = {"owner": session.owner_id, "workspace": session.workspace, "mode": session.mode,
                "created": session.created.isoformat(), "model": session.model or ""}
        pipe = self.redis.pipeline()
        pipe.hset(self._k(session.id, "meta"), mapping=meta)
        pipe.expire(self._k(session.id, "meta"), KEY_TTL_SECONDS)
        pipe.execute()

    def _cache(self, session: CodeSession) -> None:
        with self._mu:
            self._sessions[session.id] = session
            self._last_active[session.id] = datetime.now(timezone.utc)

    def restore(self, session: CodeSession, events: list[Envelope], hidden: int = 0) -> CodeSession:
        """Bring a stored session back. A live stream (from another copy) is kept as it is."""
        with self._mu:
            live = self._sessions.get(session.id)
        if live is not None and self.redis.exists(self._k(session.id, "epoch")):
            return live
        self._seed(session.id, events, hidden=hidden, mode="restore")
        self._save_meta(session)
        pipe = self.redis.pipeline()
        pipe.sadd(self._open_key(session.owner_id), session.id)
        pipe.expire(self._open_key(session.owner_id), KEY_TTL_SECONDS)
        pipe.execute()
        self._cache(session)
        return session

    def reseed(self, session_id: str, events: list[Envelope], hidden: int = 0) -> str:
        return self._seed(session_id, events, hidden=hidden, mode="reseed")

    def _seed(self, session_id: str, events: list[Envelope], *, hidden: int = 0, mode: str) -> str:
        if hidden:
            notice = Envelope(v=1, type=MessageType.SESSION_STATE, session_id=session_id,
                              payload={"notice": HIDDEN_TURNS_NOTICE.format(n=hidden)})
            events = [notice, *events]
        epoch = secrets.token_hex(6)
        bodies = [env.model_copy(update={"session_id": session_id, "seq": None}).model_dump_json() for env in events]
        self._seed_script(keys=self._keys(session_id),
                          args=[mode, epoch, self.buffer_events, self.buffer_bytes, KEY_TTL_SECONDS,
                                self._idle_ms, *bodies])
        return self.epoch(session_id)

    def epoch(self, session_id: str) -> str:
        return self.redis.get(self._k(session_id, "epoch")) or ""

    def current_seq(self, session_id: str) -> int:
        return int(self.redis.get(self._k(session_id, "seq")) or 0)

    def get(self, session_id: str, owner_id: str) -> CodeSession | None:
        with self._mu:
            session = self._sessions.get(session_id)
        if session is None or session.owner_id != str(owner_id):
            return None
        if not self.redis.exists(self._k(session_id, "epoch")):  # Redis lost it: restore from the store
            with self._mu:
                self._sessions.pop(session_id, None)
            return None
        return session

    def sweep(self, *, now: datetime | None = None) -> int:
        """Forget cached sessions idle here with nobody connected here (Redis keys expire on their own)."""
        now = now or datetime.now(timezone.utc)
        with self._mu:
            stale = [sid for sid in self._sessions
                     if not self._local_refs(sid) and now - self._last_active.get(sid, now) > self.idle_ttl]
            for sid in stale:
                self._sessions.pop(sid, None)
                self._last_active.pop(sid, None)
        for sid in stale:
            for listener in list(self._remove_listeners):
                listener(sid)
        return len(stale)

    def remove(self, session_id: str) -> None:
        """Forget a session the person deleted, on every copy."""
        with self._mu:
            session = self._sessions.pop(session_id, None)
            self._last_active.pop(session_id, None)
        if session is not None:
            self.redis.srem(self._open_key(session.owner_id), session_id)
        self.redis.delete(*self._keys(session_id), self._k(session_id, "meta"), self._k(session_id, "active"))
        for listener in list(self._remove_listeners):
            listener(session_id)

    def add_remove_listener(self, listener: Callable[[str], None]) -> None:
        self._remove_listeners.append(listener)

    def add_remote_listener(self, listener: Callable[[str, Envelope, Role | None], None]) -> None:
        self._remote.append(listener)

    # -- events -----------------------------------------------------------------------------
    def publish(self, session_id: str, env: Envelope, *, to: Target, now: datetime | None = None,
                buffer: bool = True, origin: Role | None = None) -> Envelope:
        if to not in TARGETS:
            raise ValueError(f"unknown target: {to}")
        body = env.model_copy(update={"seq": None}).model_dump_json()
        seq = self._publish_script(keys=self._keys(session_id),
                                   args=[to, body, "1" if buffer else "0", self.copy_id, origin or "",
                                         len(body) + 12, self.buffer_events, self.buffer_bytes,
                                         KEY_TTL_SECONDS, self._idle_ms, STREAM_MAXLEN])
        if int(seq) < 0:
            raise KeyError(session_id)
        with self._mu:
            self._last_active[session_id] = now or datetime.now(timezone.utc)
        return env.model_copy(update={"seq": int(seq)})

    def replay(self, session_id: str, after_seq: int, role: Role) -> tuple[list[Envelope], bool]:
        pipe = self.redis.pipeline()
        pipe.lrange(self._k(session_id, "replay"), 0, -1)
        pipe.get(self._k(session_id, "estart"))
        items, estart = pipe.execute()
        if not items:
            return [], False
        parsed = []
        for item in items:
            seq, target, _size, body = item.split("\n", 3)
            parsed.append((int(seq), target, body))
        oldest = parsed[0][0]
        truncated = after_seq < oldest - 1 and oldest - 1 > int(estart or 0)
        events = [Envelope.model_validate_json(body).model_copy(update={"seq": seq})
                  for seq, target, body in parsed if seq > after_seq and target in (role, "all")]
        return events, truncated

    # -- connections ------------------------------------------------------------------------
    def subscribe(self, session_id: str, role: Role, callback: Callable[[Envelope], None], *,
                  exclusive: bool = False) -> Callable[[], None]:
        if role not in ROLES:
            raise ValueError(f"unknown role: {role}")
        conn = uuid.uuid4().hex
        if exclusive and not self.redis.set(self._k(session_id, role), conn, nx=True, px=self.presence_ms):
            raise RoleTaken(f"A {role} is already connected.")
        pipe = self.redis.pipeline()
        pipe.hset(self._k(session_id, "conn"), conn, role)
        pipe.expire(self._k(session_id, "conn"), KEY_TTL_SECONDS)
        pipe.set(self._conn_key(conn), role, px=self.presence_ms)
        pipe.set(self._k(session_id, "active"), "1", px=self._idle_ms)
        pipe.execute()
        with self._mu:
            self._next_sub += 1
            key = self._next_sub
            self._subs.setdefault(session_id, {r: {} for r in ROLES})[role][key] = callback
            self._conns[conn] = (session_id, role, exclusive)
            self._last_active[session_id] = datetime.now(timezone.utc)
        self._ensure_reader(session_id)
        done = threading.Event()

        def unsubscribe() -> None:
            if done.is_set():
                return
            done.set()
            with self._mu:
                self._subs.get(session_id, {}).get(role, {}).pop(key, None)
                self._conns.pop(conn, None)
                self._last_active[session_id] = datetime.now(timezone.utc)
            try:
                pipe = self.redis.pipeline()
                pipe.hdel(self._k(session_id, "conn"), conn)
                pipe.delete(self._conn_key(conn))
                pipe.execute()
                if exclusive:
                    self._del_if(keys=[self._k(session_id, role)], args=[conn])
            except redis.RedisError:
                logger.warning("Nova Code hub: couldn't remove connection %s (it will expire)", conn)
            self._maybe_stop_reader(session_id)

        return unsubscribe

    def has_role(self, session_id: str, role: Role) -> bool:
        conns = self.redis.hgetall(self._k(session_id, "conn"))
        mine = [conn for conn, r in conns.items() if r == role]
        if not mine:
            return False
        pipe = self.redis.pipeline()
        for conn in mine:
            pipe.exists(self._conn_key(conn))
        alive = pipe.execute()
        dead = [conn for conn, live in zip(mine, alive, strict=True) if not live]
        if dead:
            self.redis.hdel(self._k(session_id, "conn"), *dead)
        return len(dead) < len(mine)

    # -- turn lock --------------------------------------------------------------------------
    def try_lock_turn(self, session_id: str, turn_id: str) -> bool:
        value = f"{self.copy_id}:{turn_id}"
        if not self.redis.set(self._k(session_id, "turn"), value, nx=True, px=self.lock_ms):
            return False
        with self._mu:
            self._locks[session_id] = value
        return True

    def unlock_turn(self, session_id: str, turn_id: str) -> None:
        value = f"{self.copy_id}:{turn_id}"
        with self._mu:
            if self._locks.get(session_id) == value:
                del self._locks[session_id]
        self._del_if(keys=[self._k(session_id, "turn")], args=[value])

    def turn_locked(self, session_id: str) -> bool:
        return bool(self.redis.exists(self._k(session_id, "turn")))

    # -- readers ----------------------------------------------------------------------------
    def watch(self, session_id: str) -> Callable[[], None]:
        with self._mu:
            self._watchers[session_id] += 1
        self._ensure_reader(session_id)
        done = threading.Event()

        def unwatch() -> None:
            if done.is_set():
                return
            done.set()
            with self._mu:
                self._watchers[session_id] -= 1
                if self._watchers[session_id] <= 0:
                    self._watchers.pop(session_id, None)
            self._maybe_stop_reader(session_id)

        return unwatch

    def _local_refs(self, session_id: str) -> int:
        roles = self._subs.get(session_id, {})
        return sum(len(subs) for subs in roles.values()) + self._watchers.get(session_id, 0)

    def _ensure_reader(self, session_id: str) -> None:
        with self._mu:
            if session_id in self._readers:
                return
            stop = threading.Event()
            self._readers[session_id] = stop
        try:
            last = self.redis.xrevrange(self._k(session_id, "stream"), count=1)
        except Exception:
            with self._mu:  # no reader runs: let the next subscribe or watch start one
                if self._readers.get(session_id) is stop:
                    del self._readers[session_id]
            raise
        start = last[0][0] if last else "0-0"
        threading.Thread(target=self._read, args=(session_id, start, stop), name=f"novacode-read-{session_id}",
                         daemon=True).start()

    def _maybe_stop_reader(self, session_id: str) -> None:
        with self._mu:
            if self._local_refs(session_id):
                return
            stop = self._readers.pop(session_id, None)
        if stop is not None:
            stop.set()

    def _read(self, session_id: str, last: str, stop: threading.Event) -> None:
        stream = self._k(session_id, "stream")
        while not stop.is_set() and not self._closed.is_set():
            try:
                response = self.redis.xread({stream: last}, block=1000, count=200)
            except redis.RedisError:
                logger.warning("Nova Code hub: reading %s failed; retrying", session_id)
                stop.wait(0.5)
                continue
            for _name, entries in response or []:
                for entry_id, fields in entries:
                    last = entry_id
                    if stop.is_set():
                        return
                    self._dispatch(session_id, fields)

    def _dispatch(self, session_id: str, fields: dict) -> None:
        try:
            env = Envelope.model_validate_json(fields["env"]).model_copy(update={"seq": int(fields["seq"])})
        except Exception:  # noqa: BLE001 - one bad entry must not stop the reader
            logger.exception("Nova Code hub: unreadable entry in %s", session_id)
            return
        target = fields.get("to", "ui")
        with self._mu:
            roles = self._subs.get(session_id, {})
            callbacks = [cb for role in (ROLES if target == "all" else (target,))
                         for cb in roles.get(role, {}).values()]
        for callback in callbacks:
            try:
                callback(env)
            except Exception:  # noqa: BLE001
                logger.exception("Nova Code hub: subscriber failed for %s", session_id)
        if fields.get("copy") != self.copy_id:
            origin = fields.get("origin") or None
            for listener in list(self._remote):
                try:
                    listener(session_id, env, origin)
                except Exception:  # noqa: BLE001
                    logger.exception("Nova Code hub: remote listener failed for %s", session_id)

    # -- heartbeat --------------------------------------------------------------------------
    def _heartbeat(self) -> None:
        while not self._closed.wait(self.heartbeat):
            try:
                self._beat_once()
            except redis.RedisError:
                logger.warning("Nova Code hub: heartbeat failed; retrying")

    def _beat_once(self) -> None:
        with self._mu:
            conns = dict(self._conns)
            locks = dict(self._locks)
            sessions = [sid for sid in self._subs if self._local_refs(sid)]
        pipe = self.redis.pipeline()
        for conn, (_sid, role, _exclusive) in conns.items():
            pipe.set(self._conn_key(conn), role, px=self.presence_ms)
        for sid in sessions:
            pipe.set(self._k(sid, "active"), "1", px=self._idle_ms)
        for sid in {sid for sid, _role, _exclusive in conns.values()}:
            pipe.expire(self._k(sid, "conn"), KEY_TTL_SECONDS)
        pipe.execute()
        for conn, (sid, role, exclusive) in conns.items():
            if exclusive:
                self._pexpire_if(keys=[self._k(sid, role)], args=[conn, self.presence_ms])
        for sid, value in locks.items():
            self._pexpire_if(keys=[self._k(sid, "turn")], args=[value, self.lock_ms])

    def close(self, *, abandon: bool = False) -> None:
        """Stop this copy's threads. abandon=True leaves its connections to expire (a killed process)."""
        if not abandon:
            with self._mu:
                conns = dict(self._conns)
                locks = dict(self._locks)
            for conn, (sid, role, exclusive) in conns.items():
                try:
                    self.redis.hdel(self._k(sid, "conn"), conn)
                    self.redis.delete(self._conn_key(conn))
                    if exclusive:
                        self._del_if(keys=[self._k(sid, role)], args=[conn])
                except redis.RedisError:
                    pass
            for sid, value in locks.items():
                try:
                    self._del_if(keys=[self._k(sid, "turn")], args=[value])
                except redis.RedisError:
                    pass
        self._closed.set()
        with self._mu:
            for stop in self._readers.values():
                stop.set()
            self._readers.clear()
