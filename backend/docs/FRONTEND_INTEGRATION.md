# Using the API from a web page

Every path, field and answer is in [API_REFERENCE.md](API_REFERENCE.md). This page explains the flows that need
more than one call. The website's own code for them is in `frontend/src/services/`.

## Sign in

1. `POST /api/auth/login` with `email` and `password` returns an access token and a refresh token.
2. Send `Authorization: Bearer <access token>` with every call.
3. On a 401, call `POST /api/auth/refresh` once and repeat the call. If that fails, sign in again.

One sign-in covers agents, chats and every AI service. New accounts confirm their email address first.

## Chats

`POST /api/chats` creates a chat, `PUT /api/chats/{chat_id}` adds a message, `GET /api/chats/{chat_id}` returns the
chat with all messages. The answer itself comes from `POST /api/openai/chat`.

## Create an agent

1. `POST /api/agents/files` uploads knowledge files and returns their IDs.
2. `POST /api/agents/preview` drafts an agent from a description. Nothing is saved.
3. `POST /api/agents` saves the draft. `PATCH /api/agents/{agent_id}/config` changes it later.

## Run an agent and follow it live

1. Make up a trace ID. Get a ticket from `POST /api/auth/ws-ticket` and connect to
   `/api/ws/trace/{trace_id}?ticket=...`. A ticket works once, for a few seconds.
2. `POST /api/agents/{agent_id}/run` with `message` and `payload: {"trace_id": "..."}`, the same trace ID.
3. Show the events: `planning_start`, `planning_complete`, `mission_start`, `crew_step_start`, `crew_step_complete`,
   `crew_handoff`, `validating_start`, `validating_complete`, `mission_complete`.
4. The run's own answer is the final word. Events can be missed; the answer lists the steps in `collaboration`.

## Approvals

When the answer has `hitl_pending: true`, look at `approval_type`:

| Type | What to do |
| --- | --- |
| `plan` | Show `flight_plan_steps`. Send "Yes" or "No" as the next message of the same thread. |
| `tool` | Show `GET /api/tool-executions/{execution_id}`. Send the decision to `/approval`, then call `/resume`. |
| `input` | Ask the person for the missing detail and send it as the next message. |

After `/resume` the run goes on and can stop at the next approval, so check `data.hitl_pending` again.

## Own Azure keys

`GET /api/credentials/schema` lists the names, `POST /api/credentials` saves one, `GET /api/credentials` lists the
saved names and never the values. Without own keys, Nova's own are used.

## Overview page

`GET /api/dashboard/summary` returns approvals, runs and tokens. See [dashboard-api.md](dashboard-api.md).
