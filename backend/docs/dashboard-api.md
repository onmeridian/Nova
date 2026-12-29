# Dashboard Data API Contract

Hand-off documentation for replacing fixed dashboard strings (`Compute Status: Optimal`, `Security Layer: Active`) with live, owner-scoped backend data.

## 1. `GET /api/dashboard/summary`

**Auth:** Required (`Authorization: Bearer <access_token>`). Every metric and activity row is strictly scoped to the signed-in user.

**Query Parameters**
| Name | Type | Default | Range | Description |
| --- | --- | --- | --- | --- |
| `activity_limit` | `int` | `10` | `1..50` | Max items returned in each list (`chats`, `runs_in_progress`, `waiting_for_input`, `hung_runs`, `failed_runs`, `pending_approvals.items`). |
| `hung_threshold_seconds` | `int` | `300` (`DASHBOARD_HUNG_RUN_THRESHOLD_SECONDS`) | `30..86400` | Seconds without activity after which a `running` run is classified as `hung`. |

**Hung vs. Waiting for Input Rules**
- `status == "pending_approval"` → always reported under `recent_activity.waiting_for_input` and `run_counts.waiting_for_input` (**never** classified as `hung`, regardless of age).
- `status == "running"` and `now - (updated_at ?? created_at) > hung_threshold_seconds` → reported under `recent_activity.hung_runs` (`status: "hung"`) and `run_counts.hung`.
- `status == "running"` and `now - (updated_at ?? created_at) <= hung_threshold_seconds` → reported under `recent_activity.runs_in_progress` (`status: "running"`) and `run_counts.in_progress`.
- `status == "error"` → reported under `recent_activity.failed_runs`; `run_counts.failed_this_week` counts failures completed since Monday `00:00:00 UTC`.

**Token Calculation (`tokens_this_week`)**
- Covers Monday `00:00:00 UTC` through `generated_at`.
- Sums `token_usage` records (custom agents) plus `agent_runs.token_usage` for `agent_kind == "prebuilt"` so turns are never double-counted.

**Pending Approvals (`pending_approvals`)**
- Deduplicates `tool_executions` (`status == "pending_approval"`) against `agent_runs` (`status == "pending_approval"`) by `tool_execution_id`.
- Splits counts into `tool`, `plan`, and `other` with `total = tool + plan + other`.

**Response Example (`200 OK`)**
```json
{
  "generated_at": "2026-12-22T08:10:00+00:00",
  "hung_threshold_seconds": 300,
  "tokens_this_week": {
    "total": 12450,
    "prompt": 9100,
    "completion": 3350,
    "period_start": "2026-12-21T00:00:00+00:00",
    "period_end": "2026-12-22T08:10:00+00:00"
  },
  "pending_approvals": {
    "total": 2,
    "tool": 1,
    "plan": 1,
    "other": 0,
    "items": [
      {
        "id": "tex_0123abcd",
        "kind": "tool",
        "agent_id": "custom_ops",
        "agent_name": "Ops Agent",
        "thread_id": "thr_abc",
        "run_id": "6765...",
        "created_at": "2026-12-22T08:05:00+00:00"
      }
    ]
  },
  "run_counts": {
    "in_progress": 1,
    "waiting_for_input": 2,
    "hung": 1,
    "failed_this_week": 3
  },
  "recent_activity": {
    "chats": [
      {
        "chat_id": "6765...",
        "title": "Q4 analysis",
        "agent_id": "custom_research",
        "agent_name": "Research Analyst",
        "message_count": 6,
        "updated_at": "2026-12-22T08:00:00+00:00"
      }
    ],
    "runs_in_progress": [
      {
        "run_id": "6765...",
        "agent_id": "custom_research",
        "agent_name": "Research Analyst",
        "chat_id": "6765...",
        "thread_id": "thr_1",
        "status": "running",
        "started_at": "2026-12-22T08:09:30+00:00",
        "last_activity_at": "2026-12-22T08:09:30+00:00",
        "elapsed_seconds": 30
      }
    ],
    "waiting_for_input": [
      {
        "run_id": "6765...",
        "agent_id": "custom_ops",
        "agent_name": "Ops Agent",
        "chat_id": "6765...",
        "thread_id": "thr_2",
        "status": "pending_approval",
        "approval_type": "plan",
        "tool_execution_id": null,
        "started_at": "2026-12-22T07:50:00+00:00",
        "last_activity_at": "2026-12-22T07:50:30+00:00",
        "elapsed_seconds": 1170
      }
    ],
    "hung_runs": [
      {
        "run_id": "6765...",
        "agent_id": "custom_data",
        "agent_name": "Data Agent",
        "chat_id": "6765...",
        "thread_id": "thr_3",
        "status": "hung",
        "started_at": "2026-12-22T07:40:00+00:00",
        "last_activity_at": "2026-12-22T07:40:00+00:00",
        "elapsed_seconds": 1800
      }
    ],
    "failed_runs": [
      {
        "run_id": "6765...",
        "agent_id": "custom_data",
        "agent_name": "Data Agent",
        "chat_id": "6765...",
        "thread_id": "thr_4",
        "status": "error",
        "error_code": 500,
        "started_at": "2026-12-22T07:00:00+00:00",
        "completed_at": "2026-12-22T07:00:12+00:00"
      }
    ]
  }
}
```

## 2. `GET /api/agents` — Added Fields

Each agent object now includes two additional fields:

| Field | Type | Description |
| --- | --- | --- |
| `last_used_at` | `string \| null` | ISO-8601 UTC timestamp of the signed-in user's most recent run or thread activity with this agent, or `null` if never used. Never leaks another user's activity on shared prebuilt agents. |
| `owner_name` | `string \| null` | Display name of the agent owner (`"Meridian Nova"` for built-in public prebuilt agents; resolved `name` / `username` for custom and registry agents). Never exposes another user's email or private fields. |
