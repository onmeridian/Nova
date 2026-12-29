"""Owner-scoped real-time dashboard metrics, approvals, activity, and hung-run detection."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from nova.storage import chat_messages
from nova.storage.mongo import get_db

DEFAULT_HUNG_RUN_THRESHOLD_SECONDS = max(
    30,
    min(int(os.getenv("DASHBOARD_HUNG_RUN_THRESHOLD_SECONDS", "300")), 86400),
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Any) -> Optional[datetime]:
    """Normalize BSON/ISO datetimes to timezone-aware UTC."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def _iso(value: Any) -> Optional[str]:
    dt = _as_utc(value)
    return dt.isoformat() if dt else None


def _week_start_utc(now: datetime) -> datetime:
    """Return Monday 00:00:00 UTC of the week containing ``now``."""
    utc_now = _as_utc(now) or _utcnow()
    monday = utc_now - timedelta(days=utc_now.weekday())
    return monday.replace(hour=0, minute=0, second=0, microsecond=0)


def _int_value(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _elapsed_seconds(started_or_last: Optional[datetime], now: datetime) -> int:
    if not started_or_last:
        return 0
    return max(0, int((now - started_or_last).total_seconds()))


def _get_database():
    db = get_db()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        )
    return db


async def _load_agent_names(db, user_id: str, agent_ids: set[str]) -> dict[str, str]:
    """Resolve display names only for agents the signed-in user is permitted to see."""
    if not agent_ids:
        return {}
    query = {
        "agent_id": {"$in": list(agent_ids)},
        "$or": [
            {"agent_kind": "custom", "user_id": user_id},
            {"agent_kind": "prebuilt", "managed_by": "registry", "created_by": user_id},
            {
                "agent_kind": "prebuilt",
                "visibility": "public",
                "managed_by": {"$ne": "registry"},
            },
        ],
    }
    cursor = db["agents"].find(query, {"agent_id": 1, "name": 1})
    docs = await cursor.to_list(length=max(50, len(agent_ids)))
    return {
        str(doc["agent_id"]): str(doc.get("name") or doc["agent_id"])
        for doc in docs
        if doc.get("agent_id")
    }


async def _compute_weekly_tokens(
    db,
    user_id: str,
    period_start: datetime,
) -> dict[str, Any]:
    """Sum tokens consumed this week by ``user_id`` without double-counting.

    Custom agent runs record per-turn usage in ``token_usage``.
    Prebuilt agent runs record usage on ``agent_runs.token_usage`` only.
    """
    prompt = 0
    completion = 0
    total = 0

    token_docs = await db["token_usage"].find(
        {"user_id": user_id},
        {"query_tokens": 1, "context_tokens": 1, "response_tokens": 1, "total_tokens": 1, "created_at": 1},
    ).to_list(length=5000)

    for doc in token_docs:
        created_at = _as_utc(doc.get("created_at"))
        if not created_at or created_at < period_start:
            continue
        p = _int_value(doc.get("query_tokens")) + _int_value(doc.get("context_tokens"))
        c = _int_value(doc.get("response_tokens"))
        t = _int_value(doc.get("total_tokens"))
        prompt += p
        completion += c
        total += t if t > 0 else (p + c)

    prebuilt_runs = await db["agent_runs"].find(
        {"user_id": user_id, "agent_kind": "prebuilt"},
        {"token_usage": 1, "created_at": 1},
    ).to_list(length=2000)

    for run in prebuilt_runs:
        created_at = _as_utc(run.get("created_at"))
        if not created_at or created_at < period_start:
            continue
        usage = run.get("token_usage") or {}
        if not isinstance(usage, dict):
            continue
        p = _int_value(usage.get("prompt_tokens"))
        c = _int_value(usage.get("completion_tokens"))
        t = _int_value(usage.get("total_tokens"))
        prompt += p
        completion += c
        total += t if t > 0 else (p + c)

    return {
        "total": total,
        "prompt": prompt,
        "completion": completion,
        "period_start": period_start.isoformat(),
    }


def _classify_approval_kind(raw_type: Any, *, default: str = "other") -> str:
    value = str(raw_type or "").strip().lower()
    if value == "plan":
        return "plan"
    if value == "tool":
        return "tool"
    return default


async def get_dashboard_summary(
    user_id: str,
    *,
    activity_limit: int = 10,
    hung_threshold_seconds: int = DEFAULT_HUNG_RUN_THRESHOLD_SECONDS,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Build an owner-scoped dashboard summary from live MongoDB collections."""
    db = _get_database()
    uid = str(user_id)
    current_time = _as_utc(now) or _utcnow()
    period_start = _week_start_utc(current_time)
    bounded_limit = max(1, min(int(activity_limit), 50))
    threshold = max(30, min(int(hung_threshold_seconds), 86400))

    # 1. Tokens used this week
    tokens_this_week = await _compute_weekly_tokens(db, uid, period_start)
    tokens_this_week["period_end"] = current_time.isoformat()

    # 2. Recent chats owned by user
    raw_chats = await (
        db["chats"]
        .find(
            {"user_id": uid},
            {"title": 1, "agent_id": 1, "messages": 1, "created_at": 1, "updated_at": 1},
        )
        .sort("updated_at", -1)
        .to_list(length=bounded_limit)
    )
    message_counts = await chat_messages.counts(db, raw_chats, uid)

    # 3. Active, waiting-for-input, and failed runs owned by user
    raw_runs = await (
        db["agent_runs"]
        .find(
            {"user_id": uid, "status": {"$in": ["running", "pending_approval", "error"]}},
            {
                "agent_id": 1,
                "chat_id": 1,
                "thread_id": 1,
                "status": 1,
                "approval_type": 1,
                "tool_execution_id": 1,
                "error_code": 1,
                "created_at": 1,
                "updated_at": 1,
                "completed_at": 1,
            },
        )
        .sort("created_at", -1)
        .to_list(length=500)
    )

    # 4. Pending tool executions owned by user (deduplicated against runs below)
    raw_tool_approvals = await (
        db["tool_executions"]
        .find(
            {"user_id": uid, "status": "pending_approval"},
            {
                "tool_execution_id": 1,
                "agent_id": 1,
                "agent_run_id": 1,
                "thread_id": 1,
                "created_at": 1,
                "updated_at": 1,
            },
        )
        .sort("updated_at", -1)
        .to_list(length=200)
    )

    # Resolve names for every agent referenced in the user's own records
    agent_ids: set[str] = set()
    for chat in raw_chats:
        if chat.get("agent_id"):
            agent_ids.add(str(chat["agent_id"]))
    for run in raw_runs:
        if run.get("agent_id"):
            agent_ids.add(str(run["agent_id"]))
    for exc in raw_tool_approvals:
        if exc.get("agent_id"):
            agent_ids.add(str(exc["agent_id"]))
    agent_names = await _load_agent_names(db, uid, agent_ids)

    # Partition runs cleanly:
    # - pending_approval -> waiting_for_input (NEVER marked hung)
    # - running & stale (> threshold) -> hung_runs
    # - running & fresh (<= threshold) -> runs_in_progress
    # - error -> failed_runs
    runs_in_progress: list[dict[str, Any]] = []
    waiting_for_input: list[dict[str, Any]] = []
    hung_runs: list[dict[str, Any]] = []
    failed_runs: list[dict[str, Any]] = []
    failed_this_week = 0

    approval_items: list[dict[str, Any]] = []
    seen_tool_execution_ids: set[str] = set()
    approval_counts = {"tool": 0, "plan": 0, "other": 0}

    for run in raw_runs:
        run_status = str(run.get("status") or "").lower()
        aid = str(run.get("agent_id") or "")
        started_dt = _as_utc(run.get("created_at"))
        last_dt = _as_utc(run.get("updated_at")) or started_dt
        elapsed = _elapsed_seconds(last_dt, current_time)
        base_item = {
            "run_id": str(run.get("_id") or ""),
            "agent_id": aid,
            "agent_name": agent_names.get(aid, aid),
            "chat_id": run.get("chat_id"),
            "thread_id": run.get("thread_id"),
            "started_at": _iso(started_dt),
        }

        if run_status == "pending_approval":
            kind = _classify_approval_kind(run.get("approval_type"), default="other")
            tex_id = str(run.get("tool_execution_id") or "").strip() or None
            if tex_id:
                seen_tool_execution_ids.add(tex_id)
            waiting_for_input.append({
                **base_item,
                "status": "pending_approval",
                "approval_type": kind,
                "tool_execution_id": tex_id,
                "last_activity_at": _iso(last_dt),
                "elapsed_seconds": elapsed,
            })
            approval_counts[kind] += 1
            approval_items.append({
                "id": tex_id or base_item["run_id"],
                "kind": kind,
                "agent_id": aid,
                "agent_name": agent_names.get(aid, aid),
                "thread_id": run.get("thread_id"),
                "run_id": base_item["run_id"],
                "created_at": _iso(last_dt or started_dt),
            })
        elif run_status == "running":
            if elapsed > threshold:
                hung_runs.append({
                    **base_item,
                    "status": "hung",
                    "last_activity_at": _iso(last_dt),
                    "elapsed_seconds": elapsed,
                })
            else:
                runs_in_progress.append({
                    **base_item,
                    "status": "running",
                    "last_activity_at": _iso(last_dt),
                    "elapsed_seconds": elapsed,
                })
        elif run_status == "error":
            completed_dt = _as_utc(run.get("completed_at")) or last_dt
            if completed_dt and completed_dt >= period_start:
                failed_this_week += 1
            failed_runs.append({
                **base_item,
                "status": "error",
                "error_code": run.get("error_code"),
                "completed_at": _iso(completed_dt),
            })

    # Include any pending tool executions not already linked from a pending_approval run
    for exc in raw_tool_approvals:
        tex_id = str(exc.get("tool_execution_id") or exc.get("_id") or "").strip()
        if tex_id and tex_id in seen_tool_execution_ids:
            continue
        aid = str(exc.get("agent_id") or "")
        created_iso = _iso(exc.get("updated_at") or exc.get("created_at"))
        approval_counts["tool"] += 1
        approval_items.append({
            "id": tex_id,
            "kind": "tool",
            "agent_id": aid,
            "agent_name": agent_names.get(aid, aid),
            "thread_id": exc.get("thread_id"),
            "run_id": exc.get("agent_run_id"),
            "created_at": created_iso,
        })

    chats_out = [
        {
            "chat_id": str(chat.get("_id") or ""),
            "title": str(chat.get("title") or "Untitled chat"),
            "agent_id": chat.get("agent_id"),
            "agent_name": agent_names.get(str(chat["agent_id"]), str(chat["agent_id"]))
            if chat.get("agent_id")
            else None,
            "message_count": message_counts[str(chat["_id"])],
            "updated_at": _iso(chat.get("updated_at") or chat.get("created_at")),
        }
        for chat in raw_chats
    ]

    total_approvals = approval_counts["tool"] + approval_counts["plan"] + approval_counts["other"]

    return {
        "generated_at": current_time.isoformat(),
        "hung_threshold_seconds": threshold,
        "tokens_this_week": tokens_this_week,
        "pending_approvals": {
            "total": total_approvals,
            "tool": approval_counts["tool"],
            "plan": approval_counts["plan"],
            "other": approval_counts["other"],
            "items": approval_items[:bounded_limit],
        },
        "run_counts": {
            "in_progress": len(runs_in_progress),
            "waiting_for_input": len(waiting_for_input),
            "hung": len(hung_runs),
            "failed_this_week": failed_this_week,
        },
        "recent_activity": {
            "chats": chats_out,
            "runs_in_progress": runs_in_progress[:bounded_limit],
            "waiting_for_input": waiting_for_input[:bounded_limit],
            "hung_runs": hung_runs[:bounded_limit],
            "failed_runs": failed_runs[:bounded_limit],
        },
    }
