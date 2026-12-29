# API reference

Written by `scripts/make_api_reference.py` from the backend's own routes. Do not edit it by hand: change the
route and run the script again. How the web app uses the API is in [FRONTEND_INTEGRATION.md](FRONTEND_INTEGRATION.md).

- **Address:** `http://localhost:5000` on a development machine. The website calls the same paths on its own address.
- **Sign-in:** `POST /api/auth/login` returns an access token. Send it as `Authorization: Bearer <token>` to
  every route marked with a lock (🔒).
- **Errors:** `{"detail": "..."}` with a 4xx or 5xx status. `detail` can be an object with `code` and `message`.
- **Try it:** a development server also shows every field at `/docs`. The live site does not.
- `*` marks a required field.

## Teams OAuth

### `GET /api/teams/oauth/login/{agent_id}` 🔒

Start Microsoft OAuth for an owned custom agent.

### `GET /api/teams/oauth/callback`

Pass Microsoft's redirect to the web app; nothing is linked here.

- Query: `code` (string), `state` (string), `error` (string), `error_description` (string)

### `POST /api/teams/oauth/complete` 🔒

Link Microsoft to the signed-in person, who must be the one who started.

- JSON body: `state`* (string), `code` (string or null), `error` (string or null)

## Authentication

### `GET /api/auth/usage` 🔒

Return the user's storage, daily query, and daily file upload usage.

### `POST /api/auth/sync-storage` 🔒

Force recalculate user's storage usage (Blobs + JSON).

### `POST /api/auth/login`

Authenticate user and return access + refresh tokens.

- JSON body: `email`* (string), `password`* (string)
- Returns: `access_token`* (string), `refresh_token`* (string), `token_type` (string)

### `POST /api/auth/ws-ticket` 🔒

A one-use ticket for opening a live connection (see nova.auth.ws_tickets).

### `POST /api/auth/desktop/code` 🔒

A one-time code for the desktop app, asked for by the signed-in web page.

- JSON body: `challenge`* (string)

### `POST /api/auth/desktop/token`

The desktop app trades its code and PKCE verifier for tokens.

- JSON body: `code`* (string), `verifier`* (string)
- Returns: `access_token`* (string), `refresh_token`* (string), `token_type` (string)

### `POST /api/auth/refresh`

Get a new access token using a valid refresh token.

- JSON body: `refresh_token`* (string)

### `POST /api/auth/logout` 🔒

Log out the current session by revoking its access and refresh tokens.

- JSON body: `refresh_token`* (string)

### `POST /api/auth/logout-all` 🔒

Log out all sessions belonging to the current user.

### `GET /api/auth/me` 🔒

Return the authenticated user's profile.

- Returns: `id`* (string), `name`* (string), `email`* (string), `created_at`* (string), `hit_counts` (object), `agent_hits` (object), `storage_used_bytes` (integer), `storage_limit_bytes` (integer), `is_admin` (boolean), `roles` (list of string), `daily_queries` (object or null), `avatar` (object or null)

### `PATCH /api/auth/me` 🔒

Change the caller's display name.

- JSON body: `name`* (string)

### `PUT /api/auth/me/avatar` 🔒

Save the caller's avatar choice so it follows them to every browser.

- JSON body: `avatar`* (InitialsAvatar or CharacterAvatar or MutantAvatar or ImageAvatar)

### `POST /api/auth/register`

Register a new user.

- JSON body: `name`* (string), `email`* (string), `password`* (string)

### `POST /api/auth/verify-email`

Confirm a new account with the emailed link and its password.

- JSON body: `token`* (string), `password`* (string)

### `POST /api/auth/change-password` 🔒

Change the current user's password.

- JSON body: `current_password`* (string), `new_password`* (string)

### `POST /api/auth/forgot-password`

Forgot Password

- JSON body: `email`* (string)

### `POST /api/auth/reset-password`

Set a new password using a valid reset token.

- JSON body: `token`* (string), `new_password`* (string)

## Credentials

### `GET /api/credentials/schema`

Return the credential key names required per service (from .env names).

### `GET /api/credentials` 🔒

List all credential names for the current user (values are not returned).

### `POST /api/credentials` 🔒

Add or update a credential for the current user (encrypted in DB).

- JSON body: `key_name`* (string), `value`* (string)

### `DELETE /api/credentials/{key_name}` 🔒

Delete a credential for the current user.

## Connections

### `GET /api/connections` 🔒

List the current user's provider connections (tokens are never returned).

### `GET /api/connections/{provider}/authorize-url` 🔒

Build the provider consent URL the frontend should redirect the user to.

- Query: `redirect_uri`* (string)

### `POST /api/connections/{provider}/exchange` 🔒

Complete the OAuth flow by exchanging the authorization code for tokens.

- JSON body: `code`* (string), `redirect_uri`* (string)

### `DELETE /api/connections/{provider}` 🔒

Disconnect a provider and drop its cached schemas.

## Chat History

### `POST /api/chats/generate-title` 🔒

Generate a short chat title from the first few messages using OpenAI.

- JSON body: `messages`* (list of object)

### `POST /api/chats/generate-title-stream` 🔒

Generate a chat title and stream it character by character.

- JSON body: `messages`* (list of object)

### `POST /api/chats` 🔒

Create a new chat session.

- JSON body: `agent_id` (string or null), `title` (string or null)

### `GET /api/chats` 🔒

List chat sessions for the current user, most recent first.

- Query: `agent_id` (string or null)

### `GET /api/chats/{chat_id}` 🔒

Retrieve a single chat session with all messages.

### `PUT /api/chats/{chat_id}` 🔒

Add a message, atomically remove the last turn (1-2 messages), or update title.

- JSON body: `message` (ChatMessageSchema or null), `title` (string or null), `remove_last_count` (integer or null)

### `DELETE /api/chats/{chat_id}` 🔒

Delete a chat session and its associated blobs.

### `POST /api/chats/{chat_id}/upload` 🔒

Upload a file to a specific chat, enforcing per-chat and daily file quotas.

- Form with files: `file`* (file)

## Agents

### `POST /api/agents/files` 🔒

Upload and normalize one or more attachments for use in a later agent run.

- Form with files: `files`* (list of file), `thread_id` (string or null), `chat_id` (string or null)

### `GET /api/agents/files/{file_id}` 🔒

Metadata and preview for one attachment owned by the caller.

### `DELETE /api/agents/files/{file_id}` 🔒

Remove the stored bytes, attachment record, page sidecar and vectors.

### `GET /api/agents/files/{file_id}/download` 🔒

Serve the original through an authenticated, stable download URL.

### `POST /api/agents/files/{file_id}/reindex` 🔒

Re-queue knowledge-base indexing for one owned file.

### `POST /api/agents/preview` 🔒

Generate and validate a runtime blueprint without saving it.

- JSON body: `query`* (string), `name` (string or null), `conversation_history` (string)

### `POST /api/agents/blueprint` 🔒

Save a reviewed blueprint as a private custom agent.

- JSON body: `blueprint`* (object), `knowledge_file_ids` (list of string or null)
- Returns: `id`* (string), `agent_id`* (string), `name`* (string), `description` (string), `agent_kind`* ("prebuilt" / "custom"), `status`* ("active" / "inactive" / "draft"), `visibility`* ("public" / "private"), `supports_files` (boolean), `crew_roles` (list of object), `tools` (list of string), `tool_refs` (list of ToolRef), `tool_governance` (object), `tool_metadata` (list of object), `runtime_type` (string or null), `provider` (string or null), `tags` (list of string), `is_owner` (boolean), `system_prompt` (string or null), `config` (object), `knowledge_files` (list of object), `created_at` (string or null), `updated_at` (string or null), `teams_integration` (object or null)

### `GET /api/agents` 🔒

List public prebuilt agents and custom agents owned by the user.

- Query: `agent_kind` ("prebuilt" / "custom" or null)
- Returns: a list of items with `id`* (string), `agent_id`* (string), `name`* (string), `description` (string), `agent_kind`* ("prebuilt" / "custom"), `status`* ("active" / "inactive" / "draft"), `visibility`* ("public" / "private"), `supports_files` (boolean), `crew_roles` (list of object), `tools` (list of string), `tool_refs` (list of ToolRef), `tool_governance` (object), `tool_metadata` (list of object), `runtime_type` (string or null), `provider` (string or null), `tags` (list of string), `is_owner` (boolean), `system_prompt` (string or null), `config` (object), `knowledge_files` (list of object), `created_at` (string or null), `updated_at` (string or null), `teams_integration` (object or null)

### `GET /api/agents/{agent_id}` 🔒

Get an accessible agent; custom configuration is visible only to its owner.

- Returns: `id`* (string), `agent_id`* (string), `name`* (string), `description` (string), `agent_kind`* ("prebuilt" / "custom"), `status`* ("active" / "inactive" / "draft"), `visibility`* ("public" / "private"), `supports_files` (boolean), `crew_roles` (list of object), `tools` (list of string), `tool_refs` (list of ToolRef), `tool_governance` (object), `tool_metadata` (list of object), `runtime_type` (string or null), `provider` (string or null), `tags` (list of string), `is_owner` (boolean), `system_prompt` (string or null), `config` (object), `knowledge_files` (list of object), `created_at` (string or null), `updated_at` (string or null), `teams_integration` (object or null)

### `PATCH /api/agents/{agent_id}` 🔒

Update a custom agent owned by the authenticated user.

- JSON body: `name` (string or null), `description` (string or null), `system_prompt` (string or null), `tools` (list of string or null), `tool_refs` (list of ToolRef or null), `tool_governance` (object or null), `supports_files` (boolean or null), `status` ("active" / "inactive" / "draft" or null), `config` (object or null), `knowledge_file_ids` (list of string or null)
- Returns: `id`* (string), `agent_id`* (string), `name`* (string), `description` (string), `agent_kind`* ("prebuilt" / "custom"), `status`* ("active" / "inactive" / "draft"), `visibility`* ("public" / "private"), `supports_files` (boolean), `crew_roles` (list of object), `tools` (list of string), `tool_refs` (list of ToolRef), `tool_governance` (object), `tool_metadata` (list of object), `runtime_type` (string or null), `provider` (string or null), `tags` (list of string), `is_owner` (boolean), `system_prompt` (string or null), `config` (object), `knowledge_files` (list of object), `created_at` (string or null), `updated_at` (string or null), `teams_integration` (object or null)

### `DELETE /api/agents/{agent_id}` 🔒

Delete a custom agent owned by the authenticated user.

### `POST /api/agents/{agent_id}/teams/connect` 🔒

Start Microsoft OAuth and handle existing deployment replacement.

- JSON body: `replace_existing` (boolean)

### `POST /api/agents/{agent_id}/teams/disconnect` 🔒

Disconnect the personal Teams integration for an owned custom agent.

### `POST /api/agents/{agent_id}/run` 🔒

Execute either agent kind through a stable response contract.

- JSON body: `message`* (string), `thread_id` (string or null), `chat_id` (string or null), `file_ids` (list of string or null), `payload` (object), `model_id` (string or null)
- Returns: `agent_id`* (string), `agent_kind`* ("prebuilt" / "custom"), `status`* ("success" / "error" / "pending_approval"), `response`* (string), `thread_id` (string or null), `chat_id` (string or null), `run_id` (string or null), `tool_execution_id` (string or null), `approval_type` ("plan" / "tool" / "input" or null), `data` (object), `metadata` (object)

### `GET /api/agents/{agent_id}/threads` 🔒

List switchable conversations owned by the authenticated user.

- Query: `limit` (integer)

### `GET /api/agents/{agent_id}/threads/{thread_id}/messages` 🔒

Load one owned conversation for custom or supported prebuilt agents.

- Query: `limit` (integer)

### `POST /api/agents/{agent_id}/run-file` 🔒

Upload a validated file and execute a file-capable custom agent.

- Form with files: `file`* (file), `message` (string), `thread_id` (string or null), `chat_id` (string or null), `payload` (string)
- Returns: `agent_id`* (string), `agent_kind`* ("prebuilt" / "custom"), `status`* ("success" / "error" / "pending_approval"), `response`* (string), `thread_id` (string or null), `chat_id` (string or null), `run_id` (string or null), `tool_execution_id` (string or null), `approval_type` ("plan" / "tool" / "input" or null), `data` (object), `metadata` (object)

### `GET /api/agents/{agent_id}/config` 🔒

Return the complete editable configuration for an owned custom agent.

### `PATCH /api/agents/{agent_id}/config` 🔒

Validate and update advanced blueprint configuration.

- JSON body: object

### `DELETE /api/agents/{agent_id}/history` 🔒

Clear persisted threads, messages, summaries, vectors, and token history.

### `POST /api/agents/{agent_id}/runs/{trace_id}/cancel` 🔒

Request cancellation of an in-flight agent run by trace_id.

### `DELETE /api/agents/{agent_id}/threads/{thread_id}/last-turn` 🔒

Remove the most recent user turn and its reply from DB and memory.

### `GET /api/agents/{agent_id}/context` 🔒

Return the latest custom-agent conversation context.

- Query: `limit` (integer)

### `GET /api/agents/{agent_id}/blackboard` 🔒

Return the latest shared orchestration blackboard.

### `GET /api/agents/{agent_id}/sub-agent-histories` 🔒

Return isolated specialist-agent histories from the latest run.

### `GET /api/agents/{agent_id}/export` 🔒

Export an owned custom agent as JSON or a portable runtime ZIP.

- Query: `format` ("blueprint" / "zip")

## Nova Code

### `GET /api/code/health`

Code Health

### `GET /api/code/sessions` 🔒

The owner's most recent sessions (last 7 days), newest first.

### `POST /api/code/sessions` 🔒

Create Session

- JSON body: `workspace`* (string), `mode` ("plan" / "act"), `model` (string or null)

### `GET /api/code/models` 🔒

The person's models that can use tools, and their default.

### `POST /api/code/sessions/{session_id}/images` 🔒

A pasted screenshot; the next message refers to it by id.

- Form with files: `file`* (file)

### `GET /api/code/sessions/{session_id}/images/{image_id}` 🔒

Get Image

### `PATCH /api/code/sessions/{session_id}` 🔒

Use another model from the next message on.

- JSON body: `model`* (string)

### `DELETE /api/code/sessions/{session_id}` 🔒

Remove a session and its messages for good.

### `GET /api/code/sessions/{session_id}` 🔒

Get Session

### `PUT /api/code/sessions/{session_id}/title` 🔒

Rename Session

- JSON body: `title`* (string)

### `GET /api/code/connectors` 🔒

The person's Nova connectors as the coding agent can use them: names and counts only.

### `PUT /api/code/sessions/{session_id}/connectors` 🔒

Which connectors this session's agent may use, from the next message on.

- JSON body: `connectors`* (list of string)

### `GET /api/code/skills` 🔒

List Skills

### `POST /api/code/skills` 🔒

Create Skill

- JSON body: `name`* (string), `description`* (string), `instructions`* (string), `enabled` (boolean)

### `PUT /api/code/skills/{skill_id}` 🔒

Update Skill

- JSON body: `name`* (string), `description`* (string), `instructions`* (string), `enabled` (boolean)

### `DELETE /api/code/skills/{skill_id}` 🔒

Delete Skill

### `POST /api/code/sessions/{session_id}/attach` 🔒

Use the folder already connected to another session: its driver is asked to serve this one too.

- JSON body: `from_session`* (string)

### `POST /api/code/sessions/{session_id}/side` 🔒

A read-only side chat about the session.

- JSON body: `question`* (string), `history` (list of SideMessage)

### `POST /api/code/sessions/{session_id}/driver-token` 🔒

A 12-hour token that lets the dev driver join this session, plus the command to run it.

## Models

### `GET /api/models` 🔒

My Models

### `PUT /api/models/prefs` 🔒

Save Prefs

- JSON body: `hidden` (list of string or null), `default_chat` (string or null), `default_code` (string or null)

### `POST /api/models/connections` 🔒

Add Connection

- JSON body: `id` (string or null), `provider` (string), `label` (string), `endpoint` (string), `api_version` (string), `models` (list of string), `key` (string or null)

### `PATCH /api/models/connections/{connection_id}` 🔒

Change Connection

- JSON body: `id` (string or null), `provider` (string), `label` (string), `endpoint` (string), `api_version` (string), `models` (list of string), `key` (string or null)

### `DELETE /api/models/connections/{connection_id}` 🔒

Remove Connection

### `POST /api/models/connections/test` 🔒

Test a saved connection ({id}) or one about to be saved.

- JSON body: `id` (string or null), `provider` (string), `label` (string), `endpoint` (string), `api_version` (string), `models` (list of string), `key` (string or null)

### `GET /api/admin/models/policy` 🔒

Read Policy

### `PUT /api/admin/models/policy` 🔒

Write Policy

- JSON body: `blocked_models` (list of string or null), `byok_enabled` (boolean or null), `byok_providers` (list of string or null)

## Agent Publications

### `POST /api/agents/{agent_id}/publication` 🔒

Publish an owned agent to an external website. Returns full publication details including the newly generated, high-entropy plaintext token and embed code snippets.

- JSON body: `channel` ("website"), `widget_mode` ("floating" / "embedded"), `theme` ("light" / "dark" / "system"), `primary_color` (string), `agent_title` (string or null), `greeting_message` (string), `placeholder_text` (string), `widget_position` ("bottom-right" / "bottom-left"), `allowed_origins` (list of string), `allowed_tools` (list of string), `rate_limits` (RateLimitsPolicy), `show_powered_by` (boolean)
- Returns: `publication_id`* (string), `agent_id`* (string), `status`* ("active" / "disabled" / "revoked"), `channel` (string), `publish_token` (string or null), `token_masked`* (string), `widget_mode` ("floating" / "embedded"), `theme` ("light" / "dark" / "system"), `primary_color` (string), `agent_title`* (string), `greeting_message`* (string), `placeholder_text`* (string), `widget_position` ("bottom-right" / "bottom-left"), `allowed_origins` (list of string), `allowed_tools` (list of string), `rate_limits` (object), `show_powered_by` (boolean), `embed_snippets` (object), `created_at` (string or null), `updated_at` (string or null), `rotated_at` (string or null), `revoked_at` (string or null)

### `GET /api/agents/{agent_id}/publication` 🔒

Retrieve current website publication settings for an owned agent. Returns masked token; plaintext token is never exposed after creation/rotation.

- Returns: `publication_id`* (string), `agent_id`* (string), `status`* ("active" / "disabled" / "revoked"), `channel` (string), `publish_token` (string or null), `token_masked`* (string), `widget_mode` ("floating" / "embedded"), `theme` ("light" / "dark" / "system"), `primary_color` (string), `agent_title`* (string), `greeting_message`* (string), `placeholder_text`* (string), `widget_position` ("bottom-right" / "bottom-left"), `allowed_origins` (list of string), `allowed_tools` (list of string), `rate_limits` (object), `show_powered_by` (boolean), `embed_snippets` (object), `created_at` (string or null), `updated_at` (string or null), `rotated_at` (string or null), `revoked_at` (string or null)

### `PATCH /api/agents/{agent_id}/publication` 🔒

Update publication appearance, allowed origins, rate limits, or status (active/disabled). Rejects enabling public tools in this release.

- JSON body: `status` ("active" / "disabled" or null), `widget_mode` ("floating" / "embedded" or null), `theme` ("light" / "dark" / "system" or null), `primary_color` (string or null), `agent_title` (string or null), `greeting_message` (string or null), `placeholder_text` (string or null), `widget_position` ("bottom-right" / "bottom-left" or null), `allowed_origins` (list of string or null), `allowed_tools` (list of string or null), `rate_limits` (RateLimitsPolicy or null), `show_powered_by` (boolean or null)
- Returns: `publication_id`* (string), `agent_id`* (string), `status`* ("active" / "disabled" / "revoked"), `channel` (string), `publish_token` (string or null), `token_masked`* (string), `widget_mode` ("floating" / "embedded"), `theme` ("light" / "dark" / "system"), `primary_color` (string), `agent_title`* (string), `greeting_message`* (string), `placeholder_text`* (string), `widget_position` ("bottom-right" / "bottom-left"), `allowed_origins` (list of string), `allowed_tools` (list of string), `rate_limits` (object), `show_powered_by` (boolean), `embed_snippets` (object), `created_at` (string or null), `updated_at` (string or null), `rotated_at` (string or null), `revoked_at` (string or null)

### `DELETE /api/agents/{agent_id}/publication` 🔒

Revoke website publication access for an owned agent. Marks status as 'revoked' and prevents further visitor access.

### `POST /api/agents/{agent_id}/publication/rotate-token` 🔒

Rotate public token for an owned agent. Immediately invalidates the previous token hash and returns a new plaintext token.

- Returns: `publication_id`* (string), `agent_id`* (string), `status`* ("active" / "disabled" / "revoked"), `new_publish_token`* (string), `token_masked`* (string), `embed_snippets` (object), `rotated_at`* (string), `previous_token_status` (string)

## Public Agents

### `GET /api/public/agents/threads/{thread_id}/messages`

Returns conversation history without token in URL, scoped strictly to the session's bound thread.

- Query: `publish_token` (string or null)
- Header: `Authorization` (string or null), `X-Publication-Token` (string or null)
- Returns: `thread_id`* (string), `messages` (list of PublicThreadMessage)

### `POST /api/public/agents/run`

Executes a turn without token in URL, authenticated via Authorization header.

- Query: `publish_token` (string or null)
- Header: `Authorization` (string or null), `X-Publication-Token` (string or null)
- JSON body: `message`* (string), `thread_id` (string or null), `client_turn_id` (string or null)
- Returns: `status` ("success" / "error"), `response`* (string), `thread_id`* (string), `turn_id`* (string), `completed_at`* (string)

### `POST /api/public/agents/sessions`

Creates a visitor session using X-Publication-Token header without exposing token in URL.

- Header: `X-Publication-Token` (string or null)
- JSON body: VisitorSessionCreateRequest or null
- Returns: `session_token`* (string), `thread_id`* (string), `expires_at`* (string), `session_ttl_seconds` (integer), `rate_limits` (object)

### `GET /api/public/agents/profile`

Returns profile for requests using the X-Publication-Token header without token in the URL.

- Header: `X-Publication-Token` (string or null)
- Returns: `publication_id`* (string), `agent_title`* (string), `greeting_message`* (string), `placeholder_text`* (string), `widget_mode` ("floating" / "embedded"), `theme` ("light" / "dark" / "system"), `primary_color` (string), `widget_position` ("bottom-right" / "bottom-left"), `show_powered_by` (boolean), `supports_files` (boolean)

### `GET /api/public/agents/{publish_token}`

Returns sanitized visual appearance and initial greeting for a published agent. Never exposes internal prompts, tools, credentials, or owner IDs.

- Header: `X-Publication-Token` (string or null)
- Returns: `publication_id`* (string), `agent_title`* (string), `greeting_message`* (string), `placeholder_text`* (string), `widget_mode` ("floating" / "embedded"), `theme` ("light" / "dark" / "system"), `primary_color` (string), `widget_position` ("bottom-right" / "bottom-left"), `show_powered_by` (boolean), `supports_files` (boolean)

### `POST /api/public/agents/{publish_token}/sessions`

Initiates an anonymous visitor session with synthetic guest identity and dedicated thread. Validates origin against publication policy and issues a short-lived token.

- Header: `X-Publication-Token` (string or null)
- JSON body: VisitorSessionCreateRequest or null
- Returns: `session_token`* (string), `thread_id`* (string), `expires_at`* (string), `session_ttl_seconds` (integer), `rate_limits` (object)

### `POST /api/public/agents/{publish_token}/run`

Executes a turn in strict isolation: - Default-deny all tools and integrations. - Partitioned to visitor session and public thread. - Protected by per-session and per-publication rate limits and daily turn quotas.

- Header: `Authorization` (string or null), `X-Publication-Token` (string or null)
- JSON body: `message`* (string), `thread_id` (string or null), `client_turn_id` (string or null)
- Returns: `status` ("success" / "error"), `response`* (string), `thread_id`* (string), `turn_id`* (string), `completed_at`* (string)

### `GET /api/public/agents/{publish_token}/threads/{thread_id}/messages`

Returns conversation history scoped strictly to the session's bound thread.

- Header: `Authorization` (string or null), `X-Publication-Token` (string or null)
- Returns: `thread_id`* (string), `messages` (list of PublicThreadMessage)

## Artifacts

### `POST /api/artifacts` 🔒

Create and publish an artifact owned by the authenticated user.

- JSON body: `title`* (string), `artifact_type` ("document" / "report" / "table" / "code" / "page"), `content` (string), `mode` ("editable" / "read_only"), `language` (string or null), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `change_note` (string or null)
- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `GET /api/artifacts` 🔒

List artifacts managed by the user, shared with them, or both.

- Query: `scope` ("mine" / "shared" / "all"), `artifact_type` ("document" / "report" / "table" / "code" / "page" or null)
- Returns: a list of items with `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `GET /api/artifacts/shared/{share_token}` 🔒

Open a published artifact via its independent share link.

- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `GET /api/artifacts/{artifact_id}` 🔒

Fetch an artifact by ID, for its owner or someone a published one is shared with.

- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `PATCH /api/artifacts/{artifact_id}` 🔒

Edit an artifact (the owner, or people it is shared with when mode is editable).

- JSON body: `title` (string or null), `artifact_type` ("document" / "report" / "table" / "code" / "page" or null), `content` (string or null), `language` (string or null), `change_note` (string or null)
- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `DELETE /api/artifacts/{artifact_id}` 🔒

Owner only: permanently delete an artifact and its version history.

### `PATCH /api/artifacts/{artifact_id}/mode` 🔒

Owner only: toggle publish mode between editable and read_only.

- JSON body: `mode`* ("editable" / "read_only")
- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `POST /api/artifacts/{artifact_id}/share` 🔒

Owner only: publish/share an artifact, update recipients, or rotate its link.

- JSON body: `rotate_token` (boolean), `shared_with` (list of string or null)
- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `POST /api/artifacts/{artifact_id}/publish` 🔒

Owner only: re-publish an unpublished artifact.

- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `POST /api/artifacts/{artifact_id}/unpublish` 🔒

Owner only: unpublish an artifact so others can no longer view or edit it.

- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

### `GET /api/artifacts/{artifact_id}/versions` 🔒

List full version history (who edited and when) newest first.

- Returns: a list of items with `artifact_id`* (string), `version`* (integer), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `edited_by_type`* ("user" / "agent"), `edited_by_id`* (string), `edited_by_name`* (string), `change_note`* (string), `created_at`* (string)

### `GET /api/artifacts/{artifact_id}/versions/{version}` 🔒

Fetch a specific historical version snapshot.

- Returns: `artifact_id`* (string), `version`* (integer), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `edited_by_type`* ("user" / "agent"), `edited_by_id`* (string), `edited_by_name`* (string), `change_note`* (string), `created_at`* (string)

### `POST /api/agents/{agent_id}/artifacts` 🔒

Publish an artifact owned by an agent, managed by the agent's owning user.

- JSON body: `title`* (string), `artifact_type` ("document" / "report" / "table" / "code" / "page"), `content` (string), `mode` ("editable" / "read_only"), `language` (string or null), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `change_note` (string or null)
- Returns: `artifact_id`* (string), `title`* (string), `artifact_type`* ("document" / "report" / "table" / "code" / "page"), `content`* (string), `language` (string or null), `mode`* ("editable" / "read_only"), `status`* ("published" / "unpublished"), `owner_type`* ("user" / "agent"), `owner_id`* (string), `owner_name`* (string), `manager_user_id`* (string), `share_token`* (string), `share_url`* (string), `canonical_url`* (string), `shared_with` (list of string), `current_version`* (integer), `source_chat_id` (string or null), `source_agent_id` (string or null), `source_thread_id` (string or null), `can_edit`* (boolean), `can_manage`* (boolean), `last_edited_by_type`* ("user" / "agent"), `last_edited_by_id`* (string), `last_edited_by_name`* (string), `created_at`* (string), `updated_at`* (string), `unpublished_at` (string or null)

## Dashboard

### `GET /api/dashboard/summary` 🔒

Return live dashboard data strictly scoped to the authenticated user.

- Query: `activity_limit` (integer), `hung_threshold_seconds` (integer)

## Capabilities

### `GET /api/capabilities/builder/tools` 🔒

Return active, projected tool metadata safe for automatic selection.

- Query: `limit` (integer)

### `POST /api/capabilities/mcp-servers/register` 🔒

Register a local-registry MCP server draft without accepting secrets.

- JSON body: `capability_id`* (string), `version`* (string), `name`* (string), `description` (string), `owner_team`* (string), `endpoint_ref`* (string), `authentication`* (AuthenticationSpec), `allowed_tool_names` (list of string)

### `POST /api/capabilities/mcp-servers/{capability_id}/{version}/validate` 🔒

Validate connectivity, credentials, protocol and tool schemas safely.

### `GET /api/capabilities` 🔒

List catalog records for the governed Admin UI.

- Query: `kind` (CapabilityKind or null), `status` (CapabilityStatus or null), `owner_team` (string or null), `after_id` (string or null), `limit` (integer)

### `POST /api/capabilities` 🔒

Create one immutable, human-managed capability draft.

- JSON body: `kind`* (CapabilityKind), `capability_id`* (string), `version`* (string), `status` (CapabilityStatus), `name`* (string), `description` (string), `owner`* (CapabilityOwner), `tags` (list of string), `source` (CapabilitySource or null), `runtime_health` (McpRuntimeHealth or null), `spec`* (object), `created_at` (string or null), `updated_at` (string or null), `approved_at` (string or null), `activated_at` (string or null)

### `GET /api/capabilities/{kind}/{capability_id}/{version}` 🔒

Return one exact immutable capability version.

### `POST /api/capabilities/{kind}/{capability_id}/{version}/lifecycle` 🔒

Apply an atomic, audited lifecycle transition; activation is gated.

- JSON body: `from_status`* (CapabilityStatus), `to_status`* (CapabilityStatus), `reason` (string or null)

### `POST /api/capabilities/mcp_server/{capability_id}/{version}/discover` 🔒

Stage external MCP schemas as draft candidates; never auto-activate.

### `POST /api/capabilities/mcp-tool-candidates/{capability_id}/{candidate_version}/promote` 🔒

Promote one reviewed MCP schema into a governed tool draft.

- JSON body: `tool_id`* (string), `version` (string), `name` (string or null), `description` (string or null), `category` (string or null), `risk_level` (RiskLevel or null), `policy_refs` (list of VersionedCapabilityRef), `supports_files` (boolean), `idempotent` (boolean), `timeout_seconds` (integer), `max_attempts` (integer)

## MCP Connections

### `GET /api/mcp/templates` 🔒

List Mcp Templates

- Query: `limit` (integer)

### `GET /api/mcp/connections` 🔒

List Mcp Connections

- Query: `limit` (integer)

### `POST /api/mcp/connections` 🔒

Connect Mcp

- JSON body: `name`* (string), `template_ref` (VersionedCapabilityRef or null), `endpoint` (string or null), `authentication_mode` (AuthenticationMode or null), `credential` (string or null)

### `GET /api/mcp/connections/{connection_id}/{version}` 🔒

Get Mcp Connection

### `DELETE /api/mcp/connections/{connection_id}/{version}` 🔒

Disconnect Mcp Connection

### `POST /api/mcp/inspect` 🔒

Inspect Mcp Authentication

- JSON body: `endpoint`* (string)

### `GET /api/mcp/oauth/client-metadata`

Public CIMD identity used by compatible OAuth authorization servers.

### `POST /api/mcp/oauth/start` 🔒

Start Mcp Oauth

- JSON body: `name`* (string), `endpoint` (string or null), `template_ref` (VersionedCapabilityRef or null), `client_id` (string or null), `client_secret` (string or null), `token_endpoint_auth_method` (string or null), `scopes` (list of string), `reconnect` (VersionedCapabilityRef or null)

### `GET /api/mcp/oauth/callback`

Pass the provider's redirect to the web app; nothing is connected here.

- Query: `state`* (string), `code` (string or null), `iss` (string or null), `error` (string or null)

### `POST /api/mcp/oauth/complete` 🔒

Connect the service for the signed-in person, who must be the one who started.

- JSON body: `state`* (string), `code` (string or null), `iss` (string or null), `error` (string or null)

### `POST /api/mcp/connections/{connection_id}/{version}/tools` 🔒

Select Mcp Tools

- JSON body: `selected_tool_names`* (list of string)

### `POST /api/mcp/connections/{connection_id}/{version}/versions` 🔒

Create a draft successor before changing an active tool set.

### `GET /api/mcp/connections/{connection_id}/{version}/discovered-tools` 🔒

Rediscover tools for UI display without changing activation state.

### `POST /api/mcp/connections/{connection_id}/{version}/validate` 🔒

Validate Mcp Connection

### `POST /api/mcp/connections/{connection_id}/{version}/reconnect` 🔒

Reconnect Mcp Connection

- JSON body: `credential`* (string)

## MCP Microsoft setup

### `GET /api/mcp/connections/{connection_id}/{version}/microsoft-setup` 🔒

Microsoft Setup Metadata

### `POST /api/mcp/connections/{connection_id}/{version}/microsoft-setup/start` 🔒

Microsoft Setup Start

- JSON body: `resource`* ("graph" / "partner")

### `POST /api/mcp/connections/{connection_id}/{version}/microsoft-setup/status` 🔒

Microsoft Setup Status

- JSON body: `flow_id` (string or null)

## Tool Executions

### `GET /api/tool-executions/{execution_id}` 🔒

Get Tool Execution

### `POST /api/tool-executions/{execution_id}/approval` 🔒

Decide Tool Execution

- JSON body: `decision`* (ApprovalStatus), `reason` (string or null)

### `POST /api/tool-executions/{execution_id}/resume` 🔒

Resume an owned approved execution using its encrypted original payload.

## Agent Registry

### `POST /api/agent-registry` 🔒

Create a draft registration; activation requires a successful test.

- JSON body: `agent_id`* (string), `name`* (string), `description` (string), `provider` ("azure_ai_foundry"), `supports_files` ("False"), `tags` (list of string), `provider_config`* (FoundryProviderConfig)

### `GET /api/agent-registry` 🔒

Get Registry Agents

- Query: `limit` (integer)

### `GET /api/agent-registry/{agent_id}` 🔒

Get Registry Agent

### `PATCH /api/agent-registry/{agent_id}` 🔒

Patch Registry Agent

- JSON body: `name` (string or null), `description` (string or null), `tags` (list of string or null), `provider_config` (FoundryProviderConfig or null)

### `DELETE /api/agent-registry/{agent_id}` 🔒

Delete Registry Agent

### `POST /api/agent-registry/{agent_id}/test` 🔒

Test Registry Agent

### `POST /api/agent-registry/{agent_id}/activate` 🔒

Activate Registry Agent

### `POST /api/agent-registry/{agent_id}/deactivate` 🔒

Deactivate Registry Agent

## OpenAI

### `POST /api/openai/chat` 🔒

Chat Completion

- JSON body: `messages`* (list of OpenAIMessage), `model` (string or null), `file_ids` (list of string), `previous_file_ids` (list of string)
- Returns: `response`* (string), `status` (string)

## Search

### `POST /api/search/query` 🔒

Query Search

- JSON body: `query`* (string), `top` (integer)
- Returns: `results`* (list of any), `status` (string)

### `POST /api/search/upload` 🔒

Upload Document

- Form with files: `file`* (file)

### `GET /api/search/documents` 🔒

Get Documents

### `DELETE /api/search/documents/{doc_id}` 🔒

Remove Document

## Computer Vision

### `POST /api/vision/analyze` 🔒

Analyze Image Endpoint

- Form with files: `file`* (file)

## Document Intelligence

### `POST /api/document/analyze` 🔒

Analyze Document Endpoint

- Form with files: `file`* (file)

## Language Service

### `POST /api/language/analyze` 🔒

Language Analysis

- JSON body: `text`* (string)

### `POST /api/language/key_phrases` 🔒

Extract Key Phrases Api

- JSON body: `text`* (string)

### `POST /api/language/entities` 🔒

Recognize Entities Api

- JSON body: `text`* (string)

### `POST /api/language/pii` 🔒

Recognize Pii Entities Api

- JSON body: `text`* (string)

### `POST /api/language/detect_language` 🔒

Detect Language Api

- JSON body: `text`* (string)

### `POST /api/language/summarize` 🔒

Summarize Text Api

- JSON body: `text`* (string)

## Speech Service

### `POST /api/speech/tts` 🔒

Text To Speech Endpoint

- JSON body: `text`* (string)

### `POST /api/speech/stt` 🔒

Speech To Text Endpoint

- Form with files: `file`* (file), `auto_detect_language` (boolean), `enable_analytics` (boolean)

## Translator

### `POST /api/translator/translate` 🔒

Translate Endpoint

- JSON body: `text`* (string), `to_lang` (string)

## Content Safety

### `POST /api/content_safety/analyze` 🔒

Safety Analysis

- JSON body: `text`* (string)

### `POST /api/content_safety/shield-prompt` 🔒

Evaluate a user prompt and optional documents for direct or indirect prompt injection.

- JSON body: `user_prompt`* (string), `documents` (list of string or null)

## Video Service

### `POST /api/video/upload` 🔒

Upload a video file (mp4, avi, mov, mkv, webm, wmv, flv). The video is processed synchronously through the full pipeline: frame extraction → Azure Vision → audio transcription → GPT-4 summarization. Returns the complete analysis result.

- Form with files: `file`* (file)
- Returns: `job_id`* (string), `status`* (JobStatus), `message`* (string), `result` (VideoAnalysisResult or null)

### `GET /api/video/health`

Health check for the video analysis service.

## Image Generation

### `POST /api/image/generate` 🔒

Generate Image Endpoint

- JSON body: `prompt`* (string)

## call-audit

### `POST /api/call-audit/analyze` 🔒

Accept an audio file upload, run the full Call Audit pipeline, and return a StreamingResponse of status updates and analysis results.

- Form with files: `file`* (file)

## recruitment

### `POST /api/recruitment/generate-jd` 🔒

Generate a job description.

- Form: `role`* (string)

### `POST /api/recruitment/analyze/single` 🔒

Analyze a single resume.

- Form with files: `file`* (file), `jd_text`* (string)

### `POST /api/recruitment/analyze/batch` 🔒

Analyze multiple resumes and return an Excel report.

- Form with files: `files`* (list of file), `jd_text`* (string)

## group-discussion

### `POST /api/gd/analyze` 🔒

Analyze GD via transcript text OR audio file.

- Form with files: `topic`* (string), `transcript` (string or null), `file` (file or null)

## Compliance

### `POST /api/compliance/analyze/text` 🔒

Compliance Analyze Text

- JSON body: `policy_text`* (string), `thread_id` (string or null)
- Returns: `thread_id`* (string), `response`* (string), `status`* (string)

### `POST /api/compliance/analyze/document` 🔒

Compliance Analyze Document

- Form with files: `file`* (file), `thread_id` (string or null)
- Returns: `thread_id`* (string), `filename`* (string), `response`* (string), `status`* (string)

### `GET /api/compliance/thread/{thread_id}/messages` 🔒

Compliance Get Thread Messages

## Data Insights

### `POST /api/data-insights/analyze/text` 🔒

Analyze raw text data.

- JSON body: `data`* (string), `context` (string or null)

### `POST /api/data-insights/analyze/file` 🔒

Analyze an uploaded CSV, Excel, or JSON file.

- Form with files: `file`* (file), `context` (string or null)

## Invoice & Finance

### `POST /api/invoice-finance/analyze` 🔒

Invoice Finance Analyze Document

- Form with files: `file`* (file)

## Legal Agent

### `POST /api/legal/chat` 🔒

General Legal Chat & Text Analysis (Combined)

- JSON body: `query`* (string), `thread_id` (string or null)
- Returns: `thread_id`* (string), `response`* (string), `status`* (string)

### `POST /api/legal/analyze` 🔒

File-based Document Analysis

- Form with files: `file`* (file), `context` (string or null)

### `POST /api/legal/draft` 🔒

Legal Document Drafting

- JSON body: `document_type`* (string), `parties` (string or null), `context` (string or null), `thread_id` (string or null)
- Returns: `thread_id`* (string), `response`* (string), `status`* (string)

### `GET /api/legal/history/{thread_id}` 🔒

Retrieve Thread History

- Returns: `thread_id`* (string), `messages`* (list of object)

### `POST /api/legal/download-pdf` 🔒

Generate and download PDF from text/markdown.

- JSON body: `text`* (string), `filename` (string or null)

## SQL Intelligence

### `POST /api/sql-agent/upload` 🔒

Upload and ingest data into a user-scoped DuckDB database.

- Form with files: `file`* (file), `db_name`* (string), `table_name` (string or null)

### `POST /api/sql-agent/query` 🔒

Query ingested SQL data.

- JSON body: `query`* (string), `database`* (string), `visibility` (string)
- Returns: `bot_answer`* (string), `sql` (string or null), `data` (list of object or null), `sources` (list of string)

## Health

### `GET /`

Read Root

### `GET /health`

Health Check

### `GET /api/health`

Api Health Check

## Live updates (WebSocket)

Get a ticket with `POST /api/auth/ws-ticket` and connect with `?ticket=...`. A ticket works once.

- `/api/code/ws/{session_id}`
- `/api/ws/trace/{trace_id}`
