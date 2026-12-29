"""Problems from the Nova bug report of 29 December 2026, by issue number."""

import asyncio
import io
import json
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pymongo.errors import OperationFailure

from nova.agent_hub.publishing import publication_service
from nova.agent_hub.publishing.public_execution_service import PublicExecutionBroker
from nova.agents import service as agent_service
from nova.api.routes import agent_publications, tool_executions
from nova.api.routes import chat as chat_routes
from nova.api.routes import mcp as mcp_routes
from nova.auth import service as auth_service
from nova.auth import token_revocation
from nova.files import extractors
from nova.integrations.teams import oauth as teams_oauth
from nova.secrets import encryption, key_vault
from nova.settings import settings
from nova.storage.runtime_store import AgentRuntimeStore
from nova.tools.governance.policy_engine import PolicyEngine
from nova.tools.mcp import oauth as mcp_oauth
from nova.tools.mcp.external import infer_builder_metadata
from nova.tools.schemas import ExecutionContext, ToolError, ToolResult, ToolResultStatus
from tests.test_code_tool_policy import spec
from tests.test_public_agents import create_fixture_publication, mock_db  # noqa: F401 (fixture)

USER = str(ObjectId())


def _run(coro):
    return asyncio.run(coro)


# ── #138: a deleted agent's public link stops ─────────────────────────────


def _owned_agent(monkeypatch, order):
    agent = {"_id": ObjectId(), "agent_id": "agent-test-1", "agent_kind": "custom", "user_id": "owner-123"}
    collection = MagicMock()
    collection.find_one = AsyncMock(return_value=agent)

    async def delete_one(query):
        order.append("deleted")
        return SimpleNamespace(deleted_count=1)

    collection.delete_one = delete_one
    monkeypatch.setattr(agent_service, "_collection", lambda: collection)
    monkeypatch.setattr(agent_service, "_release_agent_name", AsyncMock())
    monkeypatch.setattr(AgentRuntimeStore, "clear_agent_history", AsyncMock())
    monkeypatch.setattr("nova.agents.cleanup.delete_agent_data", AsyncMock())
    return str(agent["_id"])


def test_138_deleting_an_agent_switches_its_public_link_off(mock_db, monkeypatch):  # noqa: F811
    order = []
    agent_id = _owned_agent(monkeypatch, order)

    async def scenario():
        _, token, doc = await create_fixture_publication(mock_db)
        await agent_service.delete_custom_agent(agent_id, "owner-123")
        assert (await mock_db.agent_publications.find_one({"_id": doc["_id"]}))["status"] == "revoked"
        with pytest.raises(HTTPException) as refused:
            await PublicExecutionBroker.get_active_publication(token)
        assert refused.value.status_code == 410

    _run(scenario())
    assert order == ["deleted"]


def test_138_an_unpublished_agent_can_still_be_deleted(mock_db, monkeypatch):  # noqa: F811
    order = []
    _run(agent_service.delete_custom_agent(_owned_agent(monkeypatch, order), "owner-123"))
    assert order == ["deleted"]


def test_138_the_agent_stays_if_its_link_cannot_be_switched_off(monkeypatch):
    order = []
    agent_id = _owned_agent(monkeypatch, order)
    monkeypatch.setattr(publication_service, "revoke_publication",
                        AsyncMock(side_effect=HTTPException(status_code=500, detail="down")))
    with pytest.raises(HTTPException):
        _run(agent_service.delete_custom_agent(agent_id, "owner-123"))
    assert order == []


def test_138_no_stand_in_answers_for_a_missing_agent(mock_db):  # noqa: F811
    async def scenario():
        _, token, doc = await create_fixture_publication(mock_db)
        response, _ = await PublicExecutionBroker.create_visitor_session(token)
        session = await PublicExecutionBroker.verify_visitor_session(response.session_token)
        mock_db.agents.docs.clear()
        with pytest.raises(HTTPException) as refused:
            await PublicExecutionBroker.execute_public_turn(session, SimpleNamespace(message="Hi", thread_id=None))
        assert refused.value.status_code == 410
        stored = await mock_db.agent_publications.find_one({"_id": doc["_id"]})
        assert stored["turn_count_today"] == 0

    _run(scenario())


# ── #161: the iframe page connects, and only on permitted websites ────────


@pytest.mark.parametrize("site, allowed", [
    ("https://client.example.com", True), ("https://other.example", False), (None, False), ("nonsense", False),
])
def test_161_the_embed_page_works_only_on_a_permitted_site(mock_db, monkeypatch, site, allowed):  # noqa: F811
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://nova.example/")

    async def scenario():
        _, token, _ = await create_fixture_publication(mock_db)
        await PublicExecutionBroker.get_public_profile(token, raw_origin="https://nova.example")
        return await PublicExecutionBroker.create_visitor_session(
            token, raw_origin="https://nova.example", embedding_origin=site)

    if allowed:
        assert _run(scenario())[1] == "https://nova.example"
    else:
        with pytest.raises(HTTPException) as refused:
            _run(scenario())
        assert refused.value.status_code == 403


def test_161_a_site_cannot_vouch_for_itself_in_the_request_body(mock_db):  # noqa: F811
    async def scenario():
        _, token, _ = await create_fixture_publication(mock_db)
        await PublicExecutionBroker.create_visitor_session(
            token, raw_origin="https://evil.example", embedding_origin="https://client.example.com")

    with pytest.raises(HTTPException) as refused:
        _run(scenario())
    assert refused.value.status_code == 403


# ── #142: a guess about a connected tool never removes the approval ───────


@pytest.mark.parametrize("name, risk", [
    ("deleteCustomer", "destructive"), ("DELETECustomer", "destructive"), ("wipe_customer_data", "destructive"),
    ("resetInvoice", "destructive"), ("addEmployee", "write"), ("customer_upsert", "write"),
    ("get_customer", "sensitive_read"), ("customerThing", "sensitive_read"),
])
def test_142_guessed_tools_need_approval(name, risk):
    level, metadata = infer_builder_metadata(name, "Works with a customer invoice", {"readOnlyHint": True})
    assert (level.value, metadata.requires_approval) == (risk, True)


def test_142_only_a_trusted_read_only_hint_removes_it():
    hint = {"readOnlyHint": True}
    assert infer_builder_metadata("get_customer", "Reads", hint, trusted_annotations=True)[1].requires_approval is False
    assert infer_builder_metadata("deleteCustomer", "", hint, trusted_annotations=True)[1].requires_approval is True


@pytest.mark.parametrize("source, decision", [("generated", "approval_required"), ("trusted_annotation", "allow")])
def test_142_tools_connected_before_the_fix_ask_too(source, decision):
    context = ExecutionContext(user_id="a", tenant_id="a", agent_id="b", role="user", trace_id="t")
    assert PolicyEngine.evaluate(spec(source=source), context, {}).decision.value == decision


# ── #151: a failed approved action is reported as failed ──────────────────


@pytest.mark.parametrize("remaining", [[], [{"step": 2, "tool": "send_email"}]])
def test_151_a_failed_approved_action_is_not_completed(monkeypatch, remaining):
    store = tool_executions.ToolExecutionStore
    monkeypatch.setattr(store, "get_owned", AsyncMock(return_value={
        "agent_id": "a", "role": "user", "trace_id": "t", "agent_run_id": "run-1"}))
    monkeypatch.setattr(store, "decrypt_continuation", lambda _: {
        "pending_step": {"step": 1}, "plan": remaining, "next_step_index": 0})
    monkeypatch.setattr(store, "clear_continuation", AsyncMock())
    monkeypatch.setattr(agent_service, "get_accessible_agent", AsyncMock(return_value={}))
    monkeypatch.setattr(tool_executions.ExecutionBroker, "resume_approved", AsyncMock(return_value=ToolResult(
        status=ToolResultStatus.ERROR, trace_id="t", error=ToolError(code="x", message="The record is locked"))))
    more_steps = AsyncMock()
    monkeypatch.setattr(tool_executions.AgentExecutor, "run_async", more_steps)
    runs = SimpleNamespace(update_one=AsyncMock())
    monkeypatch.setattr(tool_executions, "get_db", lambda: {"agent_runs": runs})

    reply = _run(tool_executions.resume_tool_execution("tex_1", {"_id": USER}))

    assert reply["status"] == "error" and "The record is locked" in reply["response"]
    saved = runs.update_one.await_args.args[1]["$set"]
    assert saved["status"] == "error" and saved["completed_at"]
    more_steps.assert_not_awaited()


# ── #152: one approval starts a plan once ─────────────────────────────────


def test_152_a_plan_can_be_started_once(monkeypatch):
    stored = {"thread_id": "t", "user_id": "u", "agent_id": "a", "role": "assistant", "pair_id": "p",
              "created_at": datetime.now(timezone.utc), "metadata": {"structured_plan": [{"step": 1}]}}

    async def update_one(query, update):  # one document, matched the way MongoDB would
        started = "plan_started_at" in stored["metadata"]
        assert query.pop("metadata.plan_started_at") == {"$exists": False}
        if started or any(stored[key] != value for key, value in query.items()):
            return SimpleNamespace(modified_count=0)
        stored["metadata"]["plan_started_at"] = update["$set"]["metadata.plan_started_at"]
        return SimpleNamespace(modified_count=1)

    monkeypatch.setattr(AgentRuntimeStore, "messages_collection", SimpleNamespace(update_one=update_one))

    async def twice():
        return await asyncio.gather(AgentRuntimeStore.claim_plan(stored), AgentRuntimeStore.claim_plan(stored))

    assert sorted(_run(twice())) == [False, True]


# ── #141 and #165: connecting a service ───────────────────────────────────


class _States:
    """Just enough of a collection for one-use sign-in states."""

    def __init__(self):
        self.docs = {}

    async def insert_one(self, doc):
        self.docs[doc["_id"]] = doc

    async def find_one(self, query, projection=None):
        return self.docs.get(query["_id"])

    async def find_one_and_delete(self, query):
        doc = self.docs.get(query["_id"])
        if doc is None or any(doc.get(key) != value for key, value in query.items() if not isinstance(value, dict)):
            return None
        return self.docs.pop(query["_id"])


def _mcp_state(monkeypatch, owner):
    states = _States()
    monkeypatch.setattr(mcp_oauth, "_collection", lambda: states)
    states.docs[mcp_oauth._state_hash("s1")] = {
        "_id": mcp_oauth._state_hash("s1"), "user_id": owner, "frontend_origin": "https://nova.example",
    }
    return states


def test_141_another_person_cannot_finish_a_connection(monkeypatch):
    states = _mcp_state(monkeypatch, "attacker")
    with pytest.raises(mcp_oauth.McpOAuthError, match="another Nova account"):
        _run(mcp_oauth.McpOAuthService.callback(user_id="victim", state="s1", code="c"))
    assert states.docs, "someone else's visit must not use up the sign-in"


def test_141_the_provider_redirect_connects_nothing_by_itself(monkeypatch):
    states = _mcp_state(monkeypatch, "u1")
    app = FastAPI()
    app.include_router(mcp_routes.router)
    with TestClient(app) as client:
        reply = client.get("/api/mcp/oauth/callback?state=s1&code=c", follow_redirects=False)
        unsigned = client.post("/api/mcp/oauth/complete", json={"state": "s1", "code": "c"})
    assert reply.status_code == 303
    assert reply.headers["location"] == "https://nova.example/oauth/finish#provider=mcp&state=s1&code=c"
    assert unsigned.status_code in (401, 403)
    assert states.docs


def test_141_teams_sign_in_belongs_to_who_started_it(monkeypatch):
    states = _States()
    states.docs["s1"] = {"_id": "s1", "user_id": "attacker", "flow": {}}
    monkeypatch.setattr(teams_oauth, "get_db", lambda: {teams_oauth.OAUTH_STATES_COLLECTION: states})
    with pytest.raises(ValueError, match="another Nova account"):
        _run(teams_oauth.complete_oauth_flow({"state": "s1", "code": "c"}, "victim"))
    assert states.docs


# ── #167: refresh tokens are replaced ─────────────────────────────────────


class _Revoked:
    def __init__(self):
        self.docs = {}

    async def find_one(self, query, projection=None):
        return self.docs.get(query["jti"])

    async def update_one(self, query, update, upsert=False):
        doc = self.docs.get(query["jti"])
        if doc is None:
            self.docs[query["jti"]] = dict(update["$setOnInsert"])
        else:
            for key in update.get("$unset", {}):
                doc.pop(key, None)


def test_167_a_used_refresh_token_stops_after_a_short_overlap(monkeypatch):
    revoked, user = _Revoked(), {"_id": ObjectId(), "email": "a@example.com", "name": "A", "token_version": 1}
    monkeypatch.setattr(token_revocation, "get_revoked_tokens_collection", lambda: revoked)
    monkeypatch.setattr(auth_service, "get_users_collection", lambda: SimpleNamespace(find_one=AsyncMock(return_value=user)))
    monkeypatch.setattr(settings, "JWT_REFRESH_SECRET", "r" * 40)
    monkeypatch.setattr(settings, "JWT_SECRET", "a" * 40)
    first = auth_service.create_refresh_token({"sub": str(user["_id"]), "token_version": 1})

    def claims(token):
        return jwt.decode(token, "r" * 40, algorithms=[settings.JWT_ALGORITHM])

    second = _run(auth_service.refresh_access_token(first))["refresh_token"]
    assert claims(second)["jti"] != claims(first)["jti"]
    assert claims(second)["exp"] == claims(first)["exp"], "renewing must not make a session endless"
    _run(auth_service.refresh_access_token(first))  # another tab, at the same moment

    revoked.docs[claims(first)["jti"]]["rotated_at"] -= token_revocation.ROTATION_OVERLAP
    with pytest.raises(ValueError, match="revoked"):
        _run(auth_service.refresh_access_token(first))
    _run(auth_service.refresh_access_token(second))


def test_167_signing_out_leaves_no_overlap(monkeypatch):
    revoked = _Revoked()
    monkeypatch.setattr(token_revocation, "get_revoked_tokens_collection", lambda: revoked)
    exp = int(datetime.now(timezone.utc).timestamp()) + 600
    _run(token_revocation.retire_refresh_token("j", "u", exp))
    assert _run(token_revocation.is_refresh_token_usable("j"))
    _run(token_revocation.revoke_token("j", "u", exp))
    assert not _run(token_revocation.is_refresh_token_usable("j"))


# ── #172, #174, #184, #186, #155 and #153 ─────────────────────────────────


def test_172_safety_events_have_an_output():
    from nova.security.audit import audit_logger

    assert audit_logger.handlers and audit_logger.isEnabledFor(20)


def test_174_saved_keys_stay_readable_after_a_key_change(monkeypatch):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", old)
    monkeypatch.setattr(key_vault, "_fernet", None)
    saved, payload = key_vault._encrypt("my key"), encryption.encrypt_payload({"a": 1})

    monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", new)
    monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_PREVIOUS_KEYS", (old,), raising=False)
    monkeypatch.setattr(key_vault, "_fernet", None)
    assert key_vault._decrypt(saved) == "my key"
    assert encryption.decrypt_payload(payload) == {"a": 1}
    assert Fernet(new).decrypt(key_vault._encrypt("next").encode()) == b"next"


def test_184_the_approver_sees_the_values_but_no_secrets(monkeypatch):
    arguments = {"amount": 950, "to": "Acme", "api_key": "sk-1", "options": {"password": "x", "note": "n" * 5000}}
    record = {
        "_id": "tex_1", "status": "pending_approval", "input_hash": "h",
        "payload_ciphertext": encryption.encrypt_payload(arguments),
    }
    monkeypatch.setattr(tool_executions.ToolExecutionStore, "get_owned", AsyncMock(return_value=record))
    shown = _run(tool_executions.get_tool_execution("tex_1", {"_id": USER}))
    values = shown["input_values"]
    assert (values["amount"], values["to"]) == (950, "Acme")
    assert values["api_key"] == values["options"]["password"] == "(hidden)"
    assert len(values["options"]["note"]) < 4100
    assert "payload_ciphertext" not in shown

    record["status"] = "success"
    assert "input_values" not in _run(tool_executions.get_tool_execution("tex_1", {"_id": USER}))


@pytest.mark.parametrize("agent", [
    {"agent_kind": "prebuilt", "user_id": None},
    {"agent_kind": "custom", "user_id": "someone-else"},
])
def test_186_only_your_own_agent_can_be_published(monkeypatch, agent):
    create = AsyncMock()
    monkeypatch.setattr(agent_publications, "get_accessible_agent", AsyncMock(return_value=agent))
    monkeypatch.setattr(agent_publications, "create_publication", create)
    with pytest.raises(HTTPException) as refused:
        _run(agent_publications.publish_agent_to_website("a", MagicMock(), MagicMock(), {"_id": USER}))
    assert refused.value.status_code == 403
    create.assert_not_called()


@pytest.mark.parametrize("ids", [["file_1"], []])
def test_155_changed_knowledge_files_are_saved(monkeypatch, ids):
    agent = {"_id": ObjectId(), "agent_kind": "custom", "user_id": USER, "name": "A", "tools": []}
    save = AsyncMock()
    monkeypatch.setattr(agent_service, "get_accessible_agent", AsyncMock(return_value=agent))
    monkeypatch.setattr(agent_service, "_validate_blueprint", lambda candidate: dict(candidate))
    monkeypatch.setattr(agent_service, "_validate_active_tool_refs", AsyncMock(return_value=[]))
    monkeypatch.setattr(agent_service, "_resolve_knowledge_files", AsyncMock(side_effect=lambda file_ids, _: [{"file_id": i} for i in file_ids]))
    monkeypatch.setattr(agent_service, "_save_agent_update", save)
    monkeypatch.setattr(agent_service, "get_custom_agent_config", AsyncMock(return_value={}))
    _run(agent_service.update_custom_agent_config("a", {"name": "A", "knowledge_file_ids": ids}, USER))
    saved = save.call_args.args[1]["$set"]
    assert saved["knowledge_files"] == [{"file_id": i} for i in ids]
    assert saved["attached_file_ids"] == []


def test_153_a_file_that_unpacks_to_too_much_is_refused(monkeypatch):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * 200_000)
    monkeypatch.setattr(extractors, "MAX_UNPACKED_BYTES", 100_000, raising=False)
    for read in (
        lambda: extractors.extract_local_document(packed.getvalue(), "a.docx"),
        lambda: extractors._tabular_extract(packed.getvalue(), "a.xlsx", 1000, 200),
    ):
        assert "too large once unpacked" in read()["error"]


def test_153_long_tables_are_cut_and_say_so(monkeypatch):
    monkeypatch.setattr(extractors, "MAX_TABLE_ROWS_READ", 10, raising=False)
    result = extractors._tabular_extract(("n\n" + "1\n" * 50).encode(), "a.csv", 60000, 200)
    assert result["metadata"]["sheets"]["data"]["rows"] == 10
    assert result["truncated"]


def test_175_recordings_go_to_no_other_speech_service(monkeypatch, tmp_path):
    from nova.tools.builtin import speech_to_text as stt

    recording = tmp_path / "call.wav"
    recording.write_bytes(b"RIFF")
    monkeypatch.setattr(stt, "_resolve_audio_path", lambda path: str(recording))
    monkeypatch.setattr(stt, "_convert_to_wav", lambda path: path)
    other = MagicMock(return_value="sent elsewhere")
    monkeypatch.setattr(stt, "_transcribe_with_speech_recognition", other, raising=False)
    monkeypatch.setattr(stt, "_transcribe_with_azure", MagicMock(side_effect=RuntimeError("down")))
    monkeypatch.setenv("AZURE_SPEECH_KEY", "k")
    assert "error" in json.loads(stt.SpeechToTextTool()._run(file_path="call.wav"))
    other.assert_not_called()


# ── #169: chats can be listed without the browser's own copy ──────────────


def test_169_chats_are_listed_when_the_database_cannot_sort(monkeypatch):
    docs = [{"_id": n, "title": str(n), "updated_at": f"2026-12-0{n}"} for n in (1, 3, 2)]

    class Cursor:
        def __init__(self, broken=False):
            self.broken = broken

        def sort(self, *_):
            return Cursor(broken=True)

        async def to_list(self, length=None):
            if self.broken:
                raise OperationFailure("The index path corresponding to the specified order-by item is excluded.")
            return list(docs)

    monkeypatch.setattr(chat_routes, "_chat_history_collection", lambda: SimpleNamespace(find=lambda *_: Cursor()))
    listed = _run(chat_routes.list_chats(None, {"_id": USER}))
    assert [chat["title"] for chat in listed] == ["3", "2", "1"]
