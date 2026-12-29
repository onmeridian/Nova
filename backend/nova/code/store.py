"""Where Nova Code keeps sessions and finished turns, so they survive a restart.

MongoStore uses Nova's Cosmos DB (Mongo API) database; everything expires
RETENTION after the session's last activity through a TTL index. MemoryStore
is the fallback when Nova runs without Mongo or Cosmos stops answering, and
the store tests and the eval use it directly.
"""

from __future__ import annotations

import copy
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Protocol

from nova.storage.indexes import ensure_index

logger = logging.getLogger(__name__)

RETENTION = timedelta(days=7)
MAX_DOC_BYTES = 1_800_000
TARGET_DOC_BYTES = 1_500_000
MAX_STORED_STRING = 50_000
KEEP_STRING_ENDS = 20_000
MAX_STORED_OUTPUT = 20_000
MAX_LISTED_SESSIONS = 50
SESSIONS = "code_sessions"
TURNS = "code_turns"
TRIMMED = "\n[trimmed for storage]\n"
OUTPUT_TRIMMED = "[output trimmed]"
TOO_LARGE_NOTICE = "This turn was too large to show again"
RETRY_PRIMARY_AFTER = 60.0  # seconds in memory after a Cosmos failure before trying Cosmos again


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class SessionRecord:
    id: str
    owner_id: str
    workspace: str
    mode: str
    created_at: datetime
    last_active: datetime
    turn_count: int = 0
    model: str = ""  # "" means the default model
    title: str = ""  # the first message, one line
    folder: str = ""  # sessions sharing one connected folder have the same value
    connectors: list[str] = field(default_factory=list)  # connector ids switched on; all off by default
    outside_content: bool = False  # a connector has answered: commands ask even in Auto mode


@dataclass
class TurnRecord:
    id: str
    session_id: str
    owner_id: str
    index: int
    user_text: str
    mode: str
    messages: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    stop_reason: str = "completed"
    tokens: int = 0
    checkpoint_id: str | None = None
    started_at: datetime = field(default_factory=_now)
    ended_at: datetime | None = None
    history_lost: bool = False
    summary: str = ""  # set on the turn that summarized the earlier ones
    kept_from: int = 0  # index of the first turn still sent whole after that summary


class SessionStore(Protocol):
    async def save_session(self, rec: SessionRecord) -> None: ...
    async def get_session(self, session_id: str, owner_id: str) -> SessionRecord | None: ...
    async def list_sessions(self, owner_id: str, limit: int = MAX_LISTED_SESSIONS) -> list[SessionRecord]: ...
    async def touch(self, session_id: str) -> None: ...
    async def set_folder(self, session_id: str, owner_id: str, folder: str) -> None: ...
    async def set_title(self, session_id: str, owner_id: str, title: str) -> None: ...
    async def set_connectors(self, session_id: str, owner_id: str, connectors: list[str]) -> None: ...
    async def mark_outside_content(self, session_id: str, owner_id: str) -> None: ...
    async def delete_session(self, session_id: str, owner_id: str) -> None: ...
    async def save_turn(self, rec: TurnRecord) -> None: ...
    async def list_turns(self, session_id: str) -> list[TurnRecord]: ...
    async def delete_turns_from(self, session_id: str, index: int) -> int: ...


def title_from(user_text: str) -> str:
    text = " ".join((user_text or "").split())
    return "" if text.startswith("/compact") else text[:80]


# -- size rules --------------------------------------------------------------
def _size(doc: Any) -> int:
    return len(json.dumps(doc, default=str).encode("utf-8"))


def _cut(text: str) -> str:
    if len(text) <= MAX_STORED_STRING:
        return text
    return text[:KEEP_STRING_ENDS] + TRIMMED + text[-KEEP_STRING_ENDS:]


def _cut_strings(value: Any) -> Any:
    if isinstance(value, str):
        return _cut(value)
    if isinstance(value, list):
        return [_cut_strings(v) for v in value]
    if isinstance(value, dict):
        return {k: _cut_strings(v) for k, v in value.items()}
    return value


def _slim_event(event: dict) -> dict:
    event = copy.deepcopy(event)
    payload = event.get("payload")
    if not isinstance(payload, dict):
        return event
    if event.get("type") == "tool.output" and isinstance(payload.get("text"), str) \
            and len(payload["text"]) > MAX_STORED_OUTPUT:
        payload["text"] = OUTPUT_TRIMMED + payload["text"][-MAX_STORED_OUTPUT:]
    if event.get("type") == "approval.request":
        payload.pop("before", None)
        payload.pop("after", None)
    return event


def prepare_turn_document(rec: TurnRecord) -> dict:
    """The Cosmos document for a turn, cut down until it fits MAX_DOC_BYTES."""
    doc = asdict(rec)
    doc["_id"] = doc.pop("id")
    doc["user_text"] = _cut(doc["user_text"])
    doc["messages"] = _cut_strings(doc["messages"])
    doc["events"] = [_cut_strings(_slim_event(e)) for e in doc["events"]]
    if _size(doc) > TARGET_DOC_BYTES:  # oldest tool output first
        for event in doc["events"]:
            if _size(doc) <= TARGET_DOC_BYTES:
                break
            if event.get("type") == "tool.output":
                event["payload"]["text"] = OUTPUT_TRIMMED
    if _size(doc) > TARGET_DOC_BYTES:
        doc["events"] = [{"type": "notice", "payload": {"text": TOO_LARGE_NOTICE}}]
    if _size(doc) > TARGET_DOC_BYTES:  # oldest tool results first
        for message in doc["messages"]:
            if _size(doc) <= TARGET_DOC_BYTES:
                break
            if message.get("role") == "tool":
                message["content"] = "[result not stored]"
    if _size(doc) > MAX_DOC_BYTES:
        doc["messages"], doc["history_lost"] = [], True
    return doc


def _turn_from(doc: dict) -> TurnRecord:
    doc = dict(doc)
    doc["id"] = doc.pop("_id")
    doc.pop("expires_at", None)
    doc.pop("owner_ok", None)
    return TurnRecord(**{k: v for k, v in doc.items() if k in TurnRecord.__dataclass_fields__})


def _session_from(doc: dict) -> SessionRecord:
    doc = dict(doc)
    doc["id"] = doc.pop("_id")
    return SessionRecord(**{k: v for k, v in doc.items() if k in SessionRecord.__dataclass_fields__})


# -- in memory ---------------------------------------------------------------
class MemoryStore:
    def __init__(self) -> None:
        self.sessions: dict[str, SessionRecord] = {}
        self.turns: dict[str, TurnRecord] = {}

    async def save_session(self, rec: SessionRecord) -> None:
        self.sessions[rec.id] = copy.deepcopy(rec)

    async def get_session(self, session_id: str, owner_id: str) -> SessionRecord | None:
        rec = self.sessions.get(session_id)
        return copy.deepcopy(rec) if rec and rec.owner_id == str(owner_id) else None

    async def list_sessions(self, owner_id: str, limit: int = MAX_LISTED_SESSIONS) -> list[SessionRecord]:
        mine = [r for r in self.sessions.values() if r.owner_id == str(owner_id)]
        mine.sort(key=lambda r: r.last_active, reverse=True)
        return [copy.deepcopy(r) for r in mine[:limit]]

    async def set_title(self, session_id: str, owner_id: str, title: str) -> None:
        rec = self.sessions.get(session_id)
        if rec and rec.owner_id == str(owner_id):
            rec.title = title

    async def set_connectors(self, session_id: str, owner_id: str, connectors: list[str]) -> None:
        rec = self.sessions.get(session_id)
        if rec and rec.owner_id == str(owner_id):
            rec.connectors = list(connectors)

    async def mark_outside_content(self, session_id: str, owner_id: str) -> None:
        rec = self.sessions.get(session_id)
        if rec and rec.owner_id == str(owner_id):
            rec.outside_content = True

    async def delete_session(self, session_id: str, owner_id: str) -> None:
        rec = self.sessions.get(session_id)
        if rec and rec.owner_id == str(owner_id):
            del self.sessions[session_id]
            await self.delete_turns_from(session_id, 0)

    async def set_folder(self, session_id: str, owner_id: str, folder: str) -> None:
        rec = self.sessions.get(session_id)
        if rec and rec.owner_id == str(owner_id):
            rec.folder = folder

    async def touch(self, session_id: str) -> None:
        rec = self.sessions.get(session_id)
        if rec:
            rec.last_active = _now()

    async def save_turn(self, rec: TurnRecord) -> None:
        self.turns[rec.id] = _turn_from(prepare_turn_document(rec))
        session = self.sessions.get(rec.session_id)
        if session:
            session.turn_count = sum(1 for t in self.turns.values() if t.session_id == rec.session_id)
            session.last_active = _now()
            session.title = session.title or title_from(rec.user_text)

    async def list_turns(self, session_id: str) -> list[TurnRecord]:
        return sorted((copy.deepcopy(t) for t in self.turns.values() if t.session_id == session_id),
                      key=lambda t: t.index)

    async def delete_turns_from(self, session_id: str, index: int) -> int:
        gone = [k for k, t in self.turns.items() if t.session_id == session_id and t.index >= index]
        for k in gone:
            del self.turns[k]
        return len(gone)


# -- Cosmos (Mongo API) ------------------------------------------------------
class MongoStore:
    def __init__(self, get_db: Callable[[], Any]) -> None:
        self._get_db = get_db
        self._ready = False

    async def _db(self):
        db = self._get_db()
        if db is None:
            raise RuntimeError("Nova started without a database")
        if not self._ready:
            for name in (SESSIONS, TURNS):  # ensure_index tolerates what Cosmos won't change
                await ensure_index(db[name], "expires_at", expireAfterSeconds=0)
            await ensure_index(db[SESSIONS], [("owner_id", 1), ("last_active", -1)])
            await ensure_index(db[TURNS], [("session_id", 1), ("index", 1)])
            self._ready = True
        return db

    async def save_session(self, rec: SessionRecord) -> None:
        db = await self._db()
        doc = asdict(rec)
        doc["_id"] = doc.pop("id")
        doc["expires_at"] = rec.last_active + RETENTION
        await db[SESSIONS].replace_one({"_id": doc["_id"]}, doc, upsert=True)

    async def get_session(self, session_id: str, owner_id: str) -> SessionRecord | None:
        db = await self._db()
        doc = await db[SESSIONS].find_one({"_id": session_id, "owner_id": str(owner_id)})
        return _session_from(doc) if doc else None

    async def list_sessions(self, owner_id: str, limit: int = MAX_LISTED_SESSIONS) -> list[SessionRecord]:
        db = await self._db()
        docs = await db[SESSIONS].find({"owner_id": str(owner_id)}).sort("last_active", -1).limit(limit).to_list(limit)
        return [_session_from(d) for d in docs]

    async def set_title(self, session_id: str, owner_id: str, title: str) -> None:
        db = await self._db()
        await db[SESSIONS].update_one({"_id": session_id, "owner_id": str(owner_id)}, {"$set": {"title": title}})

    async def set_connectors(self, session_id: str, owner_id: str, connectors: list[str]) -> None:
        db = await self._db()
        await db[SESSIONS].update_one({"_id": session_id, "owner_id": str(owner_id)},
                                      {"$set": {"connectors": list(connectors)}})

    async def mark_outside_content(self, session_id: str, owner_id: str) -> None:
        db = await self._db()
        await db[SESSIONS].update_one({"_id": session_id, "owner_id": str(owner_id)},
                                      {"$set": {"outside_content": True}})

    async def delete_session(self, session_id: str, owner_id: str) -> None:
        db = await self._db()
        await db[TURNS].delete_many({"session_id": session_id, "owner_id": str(owner_id)})
        await db[SESSIONS].delete_one({"_id": session_id, "owner_id": str(owner_id)})

    async def set_folder(self, session_id: str, owner_id: str, folder: str) -> None:
        db = await self._db()
        await db[SESSIONS].update_one({"_id": session_id, "owner_id": str(owner_id)}, {"$set": {"folder": folder}})

    async def touch(self, session_id: str) -> None:
        db = await self._db()
        now = _now()
        await db[SESSIONS].update_one({"_id": session_id}, {"$set": {"last_active": now, "expires_at": now + RETENTION}})

    async def save_turn(self, rec: TurnRecord) -> None:
        db = await self._db()
        doc = prepare_turn_document(rec)
        now = _now()
        doc["expires_at"] = now + RETENTION
        await db[TURNS].replace_one({"_id": doc["_id"]}, doc, upsert=True)
        await db[SESSIONS].update_one({"_id": rec.session_id}, {"$set": {
            "last_active": now, "expires_at": now + RETENTION, "turn_count": rec.index + 1}})
        title = title_from(rec.user_text)
        if title:  # only while it has none
            await db[SESSIONS].update_one({"_id": rec.session_id, "title": {"$in": ["", None]}},
                                          {"$set": {"title": title}})

    async def list_turns(self, session_id: str) -> list[TurnRecord]:
        db = await self._db()
        docs = await db[TURNS].find({"session_id": session_id}).sort("index", 1).to_list(None)
        return [_turn_from(d) for d in docs]

    async def delete_turns_from(self, session_id: str, index: int) -> int:
        db = await self._db()
        result = await db[TURNS].delete_many({"session_id": session_id, "index": {"$gte": index}})
        await db[SESSIONS].update_one({"_id": session_id}, {"$set": {"turn_count": index}})
        return int(result.deleted_count)


class _FallbackStore:
    """Cosmos; after a failure, memory for RETRY_PRIMARY_AFTER seconds, then Cosmos again."""

    def __init__(self, primary: SessionStore) -> None:
        self.primary = primary
        self.memory = MemoryStore()
        self.memory_until = 0.0

    def __getattr__(self, name: str):
        async def call(*args, **kwargs):
            if time.monotonic() >= self.memory_until:
                try:
                    return await getattr(self.primary, name)(*args, **kwargs)
                except Exception as exc:  # noqa: BLE001 - any store failure means "use memory for now"
                    logger.warning("Nova Code store unavailable (%s); keeping sessions in memory for now.", exc)
                    self.memory_until = time.monotonic() + RETRY_PRIMARY_AFTER
            return await getattr(self.memory, name)(*args, **kwargs)
        return call


_store: _FallbackStore | MemoryStore | None = None


def set_store(store: SessionStore | None) -> None:
    """Tests choose the store; None goes back to the default."""
    global _store
    if store is None or isinstance(store, MemoryStore):
        _store = store
    else:
        _store = _FallbackStore(store)


def get_store() -> SessionStore:
    global _store
    if _store is None:
        from nova.storage.mongo import get_db
        _store = _FallbackStore(MongoStore(get_db)) if get_db() is not None else MemoryStore()
    return _store
