"""Unit tests for live dashboard summary, hung-run detection, scoping, and agent metadata."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from bson import ObjectId

from nova.agents import service as agent_service
from nova.api.routes import dashboard as dashboard_routes
from nova.dashboard import service as dashboard_service


def _run(coro):
    return asyncio.run(coro)


def _matches(doc: dict, query: dict) -> bool:
    for key, expected in query.items():
        if key == "$and":
            if not all(_matches(doc, sub) for sub in expected):
                return False
        elif key == "$or":
            if not any(_matches(doc, sub) for sub in expected):
                return False
        elif isinstance(expected, dict):
            val = doc.get(key)
            if "$in" in expected and val not in expected["$in"]:
                return False
            if "$ne" in expected and val == expected["$ne"]:
                return False
        else:
            if doc.get(key) != expected:
                return False
    return True


class _FakeCursor:
    def __init__(self, docs: list[dict]):
        self._docs = list(docs)

    def sort(self, field, direction=None):
        if isinstance(field, list):
            for key, order in reversed(field):
                self._docs.sort(key=lambda d: str(d.get(key) or ""), reverse=order < 0)
        else:
            self._docs.sort(key=lambda d: str(d.get(field) or ""), reverse=(direction or 1) < 0)
        return self

    def limit(self, count: int):
        self._docs = self._docs[:count]
        return self

    async def to_list(self, length: int = 200):
        return [dict(d) for d in self._docs[:length]]

    def __aiter__(self):
        self._iter = iter([dict(d) for d in self._docs])
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class _FakeCollection:
    def __init__(self, docs: list[dict] | None = None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, query: dict, projection: dict | None = None):
        return _FakeCursor([d for d in self.docs if _matches(d, query)])


class _FakeDB:
    def __init__(self, collections: dict[str, list[dict]]):
        self._cols = {name: _FakeCollection(docs) for name, docs in collections.items()}

    def __getitem__(self, name: str):
        return self._cols.setdefault(name, _FakeCollection())


def test_dashboard_summary_metrics_scoping_and_hung_detection(monkeypatch):
    # Wednesday 2026-12-23 12:00 UTC (current week started Monday 2026-12-21 00:00 UTC)
    now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    last_week = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    this_week = now - timedelta(hours=2)

    alice_id = "user-alice"
    bob_id = "user-bob"

    fake_db = _FakeDB({
        "agents": [
            {
                "_id": ObjectId(),
                "agent_id": "agt-custom-alice",
                "name": "Alice Ops",
                "agent_kind": "custom",
                "user_id": alice_id,
                "status": "active",
            },
            {
                "_id": ObjectId(),
                "agent_id": "agt-custom-bob",
                "name": "Bob Secret Agent",
                "agent_kind": "custom",
                "user_id": bob_id,
                "status": "active",
            },
            {
                "_id": ObjectId(),
                "agent_id": "sql_agent",
                "name": "SQL Agent",
                "agent_kind": "prebuilt",
                "visibility": "public",
                "status": "active",
            },
        ],
        "token_usage": [
            # Alice this week (custom)
            {"user_id": alice_id, "query_tokens": 100, "context_tokens": 50, "response_tokens": 75, "total_tokens": 225, "created_at": this_week},
            # Alice last week (excluded)
            {"user_id": alice_id, "query_tokens": 900, "context_tokens": 0, "response_tokens": 100, "total_tokens": 1000, "created_at": last_week},
            # Bob this week (excluded)
            {"user_id": bob_id, "query_tokens": 500, "context_tokens": 0, "response_tokens": 500, "total_tokens": 1000, "created_at": this_week},
        ],
        "chats": [
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "title": "Alice chat",
                "agent_id": "agt-custom-alice",
                "messages": [{"role": "user", "content": "hi"}],
                "updated_at": (now - timedelta(minutes=10)).isoformat(),
            },
            {
                "_id": ObjectId(),
                "user_id": bob_id,
                "title": "Bob private chat",
                "agent_id": "agt-custom-bob",
                "messages": [],
                "updated_at": now.isoformat(),
            },
        ],
        "agent_runs": [
            # Prebuilt token usage for Alice this week (added without double-counting)
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "agent_id": "sql_agent",
                "agent_kind": "prebuilt",
                "status": "success",
                "token_usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
                "created_at": this_week,
                "completed_at": this_week,
            },
            # Custom agent token usage on run doc must NOT be double-counted with token_usage
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "agent_kind": "custom",
                "status": "success",
                "token_usage": {"prompt_tokens": 999, "completion_tokens": 999, "total_tokens": 1998},
                "created_at": this_week,
                "completed_at": this_week,
            },
            # Active running (fresh: 60s <= 300s) -> runs_in_progress
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "agent_kind": "custom",
                "status": "running",
                "created_at": now - timedelta(seconds=60),
            },
            # Hung running (stale: 900s > 300s) -> hung_runs
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "agent_kind": "custom",
                "status": "running",
                "created_at": now - timedelta(seconds=900),
            },
            # Waiting for plan approval (very old: 2 hours >> 300s) -> waiting_for_input, NEVER hung!
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "agent_kind": "custom",
                "status": "pending_approval",
                "approval_type": "plan",
                "created_at": now - timedelta(hours=2),
            },
            # Waiting for tool approval linked to tex_dup (must deduplicate with tool_executions)
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "agent_kind": "custom",
                "status": "pending_approval",
                "approval_type": "tool",
                "tool_execution_id": "tex_dup",
                "created_at": now - timedelta(minutes=20),
            },
            # Failed run this week
            {
                "_id": ObjectId(),
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "agent_kind": "custom",
                "status": "error",
                "error_code": 500,
                "created_at": now - timedelta(hours=1),
                "completed_at": now - timedelta(hours=1),
            },
            # Bob's hung run & failure (MUST be excluded)
            {
                "_id": ObjectId(),
                "user_id": bob_id,
                "agent_id": "agt-custom-bob",
                "agent_kind": "custom",
                "status": "running",
                "created_at": now - timedelta(hours=3),
            },
            {
                "_id": ObjectId(),
                "user_id": bob_id,
                "agent_id": "agt-custom-bob",
                "agent_kind": "custom",
                "status": "error",
                "error_code": 500,
                "created_at": now - timedelta(minutes=5),
                "completed_at": now - timedelta(minutes=5),
            },
        ],
        "tool_executions": [
            # Duplicate of the pending_approval run above
            {
                "_id": "tex_dup",
                "tool_execution_id": "tex_dup",
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "status": "pending_approval",
                "created_at": now - timedelta(minutes=20),
            },
            # Standalone pending tool execution for Alice
            {
                "_id": "tex_solo",
                "tool_execution_id": "tex_solo",
                "user_id": alice_id,
                "agent_id": "agt-custom-alice",
                "status": "pending_approval",
                "created_at": now - timedelta(minutes=5),
            },
            # Bob's pending tool execution (excluded)
            {
                "_id": "tex_bob",
                "tool_execution_id": "tex_bob",
                "user_id": bob_id,
                "agent_id": "agt-custom-bob",
                "status": "pending_approval",
                "created_at": now - timedelta(minutes=2),
            },
        ],
    })

    monkeypatch.setattr(dashboard_service, "get_db", lambda: fake_db)

    summary = _run(
        dashboard_service.get_dashboard_summary(
            alice_id,
            activity_limit=10,
            hung_threshold_seconds=300,
            now=now,
        )
    )

    # Weekly tokens: 225 (custom token_usage) + 60 (prebuilt agent_runs) = 285
    assert summary["tokens_this_week"]["total"] == 285
    assert summary["tokens_this_week"]["prompt"] == 190
    assert summary["tokens_this_week"]["completion"] == 95

    # Approvals: 1 plan + 2 unique tool (tex_dup deduplicated + tex_solo) = 3
    assert summary["pending_approvals"]["total"] == 3
    assert summary["pending_approvals"]["plan"] == 1
    assert summary["pending_approvals"]["tool"] == 2
    assert summary["pending_approvals"]["other"] == 0

    # Hung vs active vs waiting vs failed
    assert summary["run_counts"] == {
        "in_progress": 1,
        "waiting_for_input": 2,
        "hung": 1,
        "failed_this_week": 1,
    }
    assert len(summary["recent_activity"]["runs_in_progress"]) == 1
    assert summary["recent_activity"]["runs_in_progress"][0]["status"] == "running"

    assert len(summary["recent_activity"]["waiting_for_input"]) == 2
    assert all(r["status"] == "pending_approval" for r in summary["recent_activity"]["waiting_for_input"])

    assert len(summary["recent_activity"]["hung_runs"]) == 1
    assert summary["recent_activity"]["hung_runs"][0]["status"] == "hung"
    assert summary["recent_activity"]["hung_runs"][0]["elapsed_seconds"] == 900

    assert len(summary["recent_activity"]["failed_runs"]) == 1
    assert summary["recent_activity"]["failed_runs"][0]["error_code"] == 500

    # Cross-user scoping: only Alice's chat appears
    assert [c["title"] for c in summary["recent_activity"]["chats"]] == ["Alice chat"]
    assert summary["recent_activity"]["chats"][0]["agent_name"] == "Alice Ops"


def test_list_agents_includes_scoped_last_used_and_owner_name(monkeypatch):
    alice_oid = ObjectId()
    bob_oid = ObjectId()
    alice_id = str(alice_oid)
    bob_id = str(bob_oid)
    alice_used = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
    bob_used = datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc)

    fake_db = _FakeDB({
        "users": [
            {"_id": alice_oid, "name": "Alice Smith", "email": "alice@example.com"},
            {"_id": bob_oid, "name": "Bob Jones", "email": "bob@example.com"},
        ],
        "agents": [
            {
                "_id": ObjectId(),
                "agent_id": "agt-alice",
                "name": "Alice Agent",
                "agent_kind": "custom",
                "user_id": alice_id,
                "status": "active",
            },
            {
                "_id": ObjectId(),
                "agent_id": "sql_agent",
                "name": "SQL Agent",
                "agent_kind": "prebuilt",
                "visibility": "public",
                "status": "active",
            },
            {
                "_id": ObjectId(),
                "agent_id": "agt-bob",
                "name": "Bob Agent",
                "agent_kind": "custom",
                "user_id": bob_id,
                "status": "active",
            },
        ],
        "agent_runs": [
            {"user_id": alice_id, "agent_id": "agt-alice", "created_at": alice_used},
            # Bob ran the shared prebuilt SQL Agent more recently — Alice must NOT see Bob's timestamp
            {"user_id": bob_id, "agent_id": "sql_agent", "created_at": bob_used},
        ],
        "threads": [],
    })

    monkeypatch.setattr(agent_service, "get_db", lambda: fake_db)
    monkeypatch.setattr(agent_service, "settings", SimpleNamespace(MONGODB_COLLECTION_NAME="users"))

    agents = _run(agent_service.list_agents(alice_id))
    by_id = {a["agent_id"]: a for a in agents}

    assert set(by_id.keys()) == {"agt-alice", "sql_agent"}
    assert by_id["agt-alice"]["owner_name"] == "Alice Smith"
    assert by_id["agt-alice"]["last_used_at"] == alice_used.isoformat()

    assert by_id["sql_agent"]["owner_name"] == "Meridian Nova"
    assert by_id["sql_agent"]["last_used_at"] is None


def test_dashboard_route_passes_authenticated_user(monkeypatch):
    captured = {}

    async def fake_summary(user_id, *, activity_limit, hung_threshold_seconds):
        captured["user_id"] = user_id
        captured["activity_limit"] = activity_limit
        captured["hung_threshold_seconds"] = hung_threshold_seconds
        return {"ok": True}

    monkeypatch.setattr(dashboard_routes, "get_dashboard_summary", fake_summary)

    result = _run(
        dashboard_routes.dashboard_summary(
            activity_limit=5,
            hung_threshold_seconds=180,
            current_user={"_id": "user-42"},
        )
    )
    assert result == {"ok": True}
    assert captured == {
        "user_id": "user-42",
        "activity_limit": 5,
        "hung_threshold_seconds": 180,
    }
