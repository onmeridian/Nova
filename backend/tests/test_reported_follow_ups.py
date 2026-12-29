"""Second batch of problems from the Nova bug report of 29 December 2026, by issue number."""

import asyncio
import json
import threading
import wave
import zipfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import OperationFailure

from nova.agents import cleanup
from nova.agents import service as agent_service
from nova.api.routes import auth as auth_routes
from nova.api.routes import tool_executions
from nova.auth import login_guard, ws_tickets
from nova.auth import service as auth_service
from nova.auth.dependencies import get_current_user
from nova.files import store as file_store
from nova.integrations.azure_ai import azure_speech, azure_vision
from nova.integrations.azure_ai.errors import AnalysisFailed
from nova.llm import azure_openai
from nova.orchestration.graph import AgentExecutor
from nova.orchestration.steps import execute
from nova.prebuilt_agents.call_audit import service as call_audit
from nova.settings import settings
from nova.storage.runtime_store import AgentRuntimeStore
from nova.storage.sorting import newest_first
from nova.tools.builtin.send_email import EmailTool
from nova.tools.governance.agent_tool_policy import AgentToolPolicy
from nova.tools.governance.execution_broker import ExecutionBroker
from nova.tools.governance.tool_execution_store import ToolExecutionStore
from nova.tools.schemas import ExecutionContext, ToolRef, ToolResult, ToolResultStatus


def _run(coro):
    return asyncio.run(coro)


class Table:
    """A small in-memory collection."""

    def __init__(self, *docs):
        self.docs = [dict(doc) for doc in docs]

    @staticmethod
    def _fits(doc, query):
        for key, want in query.items():
            value = doc.get(key)
            if isinstance(want, dict):
                if "$in" in want and value not in want["$in"]:
                    return False
                if "$ne" in want and value == want["$ne"]:
                    return False
            elif value != want:
                return False
        return True

    def find(self, query, projection=None):
        found = [dict(doc) for doc in self.docs if self._fits(doc, query)]

        class Cursor:
            async def to_list(self, length=None):
                return found

            async def __aiter__(self):
                for doc in found:
                    yield doc

        return Cursor()

    async def find_one(self, query, projection=None):
        return next((dict(doc) for doc in self.docs if self._fits(doc, query)), None)

    async def find_one_and_update(self, query, update, upsert=False, return_document=None):
        doc = next((doc for doc in self.docs if self._fits(doc, query)), None)
        if doc is None:
            doc = {**query, **update.get("$setOnInsert", {})}
            self.docs.append(doc)
        doc.update(update.get("$set", {}))
        for key, amount in update.get("$inc", {}).items():
            doc[key] = doc.get(key, 0) + amount
        return dict(doc)

    async def update_one(self, query, update):
        await self.find_one_and_update(query, update)

    async def delete_many(self, query):
        self.docs = [doc for doc in self.docs if not self._fits(doc, query)]

    def ids(self):
        return {doc["_id"] for doc in self.docs}


class Database(dict):
    def __missing__(self, name):
        self[name] = Table()
        return self[name]


# ── #148: a person approves every finished email ──────────────────────────


@pytest.fixture
def email_run(monkeypatch):
    sent, asked, prompts = [], [], []

    async def ask(ref, arguments, context, **options):
        asked.append((ref, arguments, options["idempotency_key"]))
        return ToolResult(status=ToolResultStatus.PENDING_APPROVAL, trace_id="t", tool_execution_id=f"tex-{len(asked)}")

    def write(**options):
        prompts.append(options["messages"][0]["content"])
        text = json.dumps({"subject": "Meeting", "body": "Dear all, call <PII_PHONE_1>. Best regards, Nova"})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    monkeypatch.setenv("LLM_PROVIDER", "azure")
    monkeypatch.setattr(settings, "ENABLE_GOVERNED_TOOL_RUNTIME", False)
    monkeypatch.setattr(EmailTool, "_run", lambda self, **values: sent.append(values) or "Sent")
    monkeypatch.setattr(ExecutionBroker, "execute", ask)
    monkeypatch.setattr(execute, "_runtime_completion", write)
    checkpoints = []

    async def attach(execution_id, **values):
        checkpoints.append(values["continuation"])

    monkeypatch.setattr(ToolExecutionStore, "attach_continuation", attach)
    return SimpleNamespace(sent=sent, asked=asked, checkpoints=checkpoints)


def _email_state(plan):
    return {
        "blueprint": {"tools": ["send_email"], "crew_roles": []},
        "query": "Email ann@example.com and bob@example.com that the meeting is at 10. Phone <PII_PHONE_1>",
        "pii_map": {"<PII_PHONE_1>": "+91 98765 43210"},
        "user_id": "user-1", "tenant_id": "user-1", "agent_id": "agent-1", "trace_id": "trace-1",
        "structured_plan": plan, "blackboard": {}, "agent_config": {"sub_agents": [], "executor_policy": {"email_strategy": "broadcast"}},
    }


def _pause(state):
    from nova.security.guardrails import GuardrailEngine

    async def scenario():
        GuardrailEngine.set_runtime_pii_map(state["pii_map"])
        return await execute.execution_node(state)

    return _run(scenario())


def test_148_each_finished_email_waits_for_its_own_approval(email_run):
    plan = [{"step": 1, "tool": "send_email", "task": "Send the email", "input": {}, "output_key": "mail"},
            {"step": 2, "tool": "none", "task": "Say that it is done", "input": {}}]
    result = _pause(_email_state(plan))
    assert result["error"] == "HITL_REQUIRED"
    assert email_run.sent == []
    ref, values, first_key = email_run.asked[0]
    assert ref.tool_id == "send_email"
    assert values["recipient"] == "ann@example.com"
    assert "+91 98765 43210" in values["body"]  # what is approved is what is sent

    # The run goes on after the first approval, in a new request
    saved = json.loads(json.dumps(email_run.checkpoints[0]))
    rest = saved["plan"][saved["next_step_index"]:]
    assert [step.get("only_recipient") for step in rest] == ["bob@example.com", None]
    assert rest[0]["output_key"] != "mail"
    _pause({**_email_state(rest), "query": saved["query"], "pii_map": saved["pii_map"]})
    _, values, second_key = email_run.asked[1]
    assert values["recipient"] == "bob@example.com"
    assert "+91 98765 43210" in values["body"]
    assert first_key != second_key
    assert len(email_run.checkpoints[1]["plan"]) == 2  # nobody is added twice
    assert email_run.sent == []


def test_148_the_resumed_run_knows_the_hidden_values(monkeypatch):
    seen = {}

    async def run_async(**options):
        seen.update(options)
        return {"status": "success", "message": "ok", "pii_map": options["pii_map"]}

    monkeypatch.setattr(ToolExecutionStore, "get_owned", AsyncMock(return_value={
        "agent_id": "a", "role": "agent", "trace_id": "t"}))
    monkeypatch.setattr(ToolExecutionStore, "decrypt_continuation", lambda doc: {
        "plan": [{"step": 1}, {"step": 2}], "next_step_index": 1, "pii_map": {"<PII_PHONE_1>": "123"}})
    monkeypatch.setattr(ToolExecutionStore, "clear_continuation", AsyncMock())
    monkeypatch.setattr(ExecutionBroker, "resume_approved", AsyncMock(return_value=ToolResult(
        status=ToolResultStatus.SUCCESS, data={"content": "Sent"}, trace_id="t", tool_execution_id="x")))
    monkeypatch.setattr(agent_service, "get_accessible_agent", AsyncMock(return_value={}))
    monkeypatch.setattr(AgentExecutor, "run_async", run_async)
    answer = _run(tool_executions.resume_tool_execution("x", {"_id": "user-1"}))
    assert seen["pii_map"] == {"<PII_PHONE_1>": "123"}
    assert "pii_map" not in answer["data"]


def test_148_only_agents_with_the_email_tool_may_send(monkeypatch):
    asked = []

    async def find_one(query, projection=None):
        asked.append(query)
        return {}

    monkeypatch.setattr(AgentToolPolicy, "collection", staticmethod(lambda: SimpleNamespace(find_one=find_one)))
    context = ExecutionContext(user_id="u", tenant_id="u", agent_id="a", role="agent", trace_id="t")
    _run(AgentToolPolicy.resolve(context, ToolRef(tool_id="send_email", version="1.0.0")))
    _run(AgentToolPolicy.resolve(context, ToolRef(tool_id="web_search", version="1.0.0")))
    assert {"tools": "send_email", "tool_refs.tool_id": {"$ne": "send_email"}} in asked[0]["$or"]
    assert "$or" not in asked[1] and "tool_refs" in asked[1]


def test_148_an_email_that_did_not_go_out_is_an_error(monkeypatch):
    monkeypatch.delenv("AZURE_COMMUNICATION_CONNECTION_STRING", raising=False)
    monkeypatch.setattr("nova.tools.builtin.send_email.os.getenv", lambda *a: None)
    with pytest.raises(RuntimeError, match="not sent"):
        EmailTool()._run(recipient="ann@example.com", subject="Hi", body="Hi")


# ── #149: waiting for an AI service does not stop the server ──────────────


def test_149_the_server_answers_while_the_model_is_thinking(monkeypatch):
    others_answered = threading.Event()
    monkeypatch.setattr(execute, "_runtime_completion", lambda **options: others_answered.wait(5))

    async def scenario():
        waiting = asyncio.create_task(execute._completion(model="m"))
        await asyncio.sleep(0.05)
        others_answered.set()  # never reached while the event loop is blocked
        return await waiting

    assert _run(scenario()) is True


# ── #170: no access token in the address of a live connection ─────────────


def test_170_a_signed_in_person_gets_a_ticket(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    app = FastAPI()
    app.include_router(auth_routes.router)
    client = TestClient(app)
    assert client.post("/api/auth/ws-ticket").status_code in (401, 403)
    app.dependency_overrides[get_current_user] = lambda: {"_id": "user-1"}
    answer = client.post("/api/auth/ws-ticket", headers={"Authorization": "Bearer the-access-token"}).json()
    assert "the-access-token" not in answer["ticket"]
    assert _run(ws_tickets.redeem_ticket(answer["ticket"])) == "the-access-token"
    assert _run(ws_tickets.redeem_ticket(answer["ticket"])) is None


# ── #171: guessing passwords gets slower ──────────────────────────────────


@pytest.fixture
def sign_in(monkeypatch):
    failures = Table()
    monkeypatch.setattr(login_guard, "_collection", lambda: failures)

    async def authenticate(email, password):
        if password != "right" or email != "ann@example.com":
            raise auth_service.BadCredentials("Invalid email or password")
        return {"access_token": "a", "refresh_token": "r", "token_type": "bearer",
                "user": {"id": "1", "name": "Ann", "email": email}}

    monkeypatch.setattr(auth_routes, "authenticate_user", authenticate)
    monkeypatch.setattr(auth_routes, "enforce_rate_limit", AsyncMock())
    ip = SimpleNamespace(value="1.1.1.1")
    monkeypatch.setattr(auth_routes, "get_client_ip", lambda request: ip.value)
    app = FastAPI()
    app.include_router(auth_routes.router)
    client = TestClient(app)

    def attempt(password, email="ann@example.com"):
        return client.post("/api/auth/login", json={"email": email, "password": password})

    def pass_time(seconds):
        for doc in failures.docs:
            doc["last_failed_at"] -= timedelta(seconds=seconds)

    return SimpleNamespace(attempt=attempt, pass_time=pass_time, failures=failures, ip=ip)


@pytest.mark.parametrize("email", ["ann@example.com", "nobody@example.com"])
def test_171_wrong_passwords_make_people_wait_longer(sign_in, email):
    assert [sign_in.attempt("wrong", email).status_code for _ in range(5)] == [401] * 5
    refused = sign_in.attempt("right", email)
    assert refused.status_code == 429
    assert 0 < int(refused.headers["Retry-After"]) <= 60
    sign_in.pass_time(61)
    assert sign_in.attempt("wrong", email).status_code == 401
    assert 60 < int(sign_in.attempt("wrong", email).headers["Retry-After"]) <= 120
    assert all(email not in str(doc) for doc in sign_in.failures.docs)


def test_171_the_owner_can_sign_in_while_a_stranger_guesses(sign_in):
    for _ in range(6):
        sign_in.attempt("wrong")
    sign_in.ip.value = "2.2.2.2"
    assert sign_in.attempt("right").status_code == 200
    assert sign_in.failures.docs == []


def test_171_many_addresses_do_not_help(sign_in):
    for number in range(20):
        sign_in.ip.value = f"3.3.3.{number}"
        assert sign_in.attempt("wrong").status_code == 401
    sign_in.ip.value = "4.4.4.4"
    assert sign_in.attempt("wrong").status_code == 429


def test_171_the_count_starts_again_after_a_day(sign_in):
    for _ in range(4):
        sign_in.attempt("wrong")
    for doc in sign_in.failures.docs:
        doc["first_failed_at"] -= timedelta(hours=25)
    sign_in.attempt("wrong")
    assert {doc["count"] for doc in sign_in.failures.docs} == {1}


def test_171_a_new_password_ends_the_wait(sign_in, monkeypatch):
    for _ in range(5):
        sign_in.attempt("wrong")
    users = MagicMock()
    users.find_one = AsyncMock(return_value={"_id": 1, "email": "ann@example.com"})
    users.update_one = AsyncMock(return_value=SimpleNamespace(modified_count=1))
    monkeypatch.setattr(auth_service, "get_users_collection", lambda: users)
    _run(auth_service.reset_password("token", "a new password"))
    assert sign_in.attempt("right").status_code == 200


# ── #178: deleting a chat or an agent deletes what it stored ──────────────

ME = "user-1"


@pytest.fixture
def stored(monkeypatch):
    db = Database()
    monkeypatch.setattr(cleanup, "get_db", lambda: db)
    monkeypatch.setattr(file_store, "_collection", lambda: db["attachments"])

    async def delete(file_id, user_id):
        await db["attachments"].delete_many({"_id": file_id, "user_id": user_id})

    monkeypatch.setattr(cleanup.AttachmentStore, "delete", delete)
    for name in ("threads", "messages", "summaries", "vectors"):
        monkeypatch.setattr(AgentRuntimeStore, f"{name}_collection", db[name])
    monkeypatch.setattr("nova.memory.vector_store.ChromaMemoryStore.is_available", classmethod(lambda cls: False))
    return db


def test_178_a_deleted_chat_leaves_nothing_behind(stored):
    stored["agent_runs"] = Table(
        {"_id": "r1", "user_id": ME, "chat_id": "c1", "thread_id": "t1"},
        {"_id": "r2", "user_id": ME, "chat_id": "c1", "thread_id": "shared"},
        {"_id": "r3", "user_id": ME, "chat_id": "c2", "thread_id": "shared"},
        {"_id": "r4", "user_id": "someone", "chat_id": "c1", "thread_id": "t1"},
    )
    stored["attachments"].docs = [
        {"_id": "gone", "user_id": ME, "thread_id": "t1"},
        {"_id": "knowledge", "user_id": ME, "thread_id": "t1"},
        {"_id": "other-chat", "user_id": ME, "thread_id": "shared"},
        {"_id": "not-mine", "user_id": "someone", "thread_id": "t1"},
    ]
    stored["agents"] = Table({"_id": 1, "agent_id": "a", "user_id": ME, "knowledge_files": [{"file_id": "knowledge"}]})
    for name in ("messages", "summaries", "vectors", "threads", "tool_executions"):
        stored[name].docs = [{"_id": "x", "user_id": ME, "thread_id": "t1"},
                             {"_id": "y", "user_id": ME, "thread_id": "shared"}]
    _run(cleanup.delete_chat_data("c1", ME))
    assert stored["agent_runs"].ids() == {"r3", "r4"}
    assert stored["attachments"].ids() == {"knowledge", "other-chat", "not-mine"}
    for name in ("messages", "summaries", "vectors", "threads", "tool_executions"):
        assert stored[name].ids() == {"y"}, name


def test_178_a_deleted_agent_leaves_only_what_others_use(stored):
    agent = {"_id": 1, "agent_id": "a", "user_id": ME,
             "knowledge_files": [{"file_id": "own"}, {"file_id": "shared"}, {"file_id": "in-chat-of-b"}]}
    stored["agents"] = Table(agent, {"_id": 2, "agent_id": "b", "user_id": ME, "knowledge_files": [{"file_id": "shared"}]})
    stored["attachments"].docs = [
        {"_id": "own", "user_id": ME}, {"_id": "shared", "user_id": ME},
        {"_id": "in-chat-of-b", "user_id": ME, "agent_id": "b"},
        {"_id": "sent-to-a", "user_id": ME, "agent_id": "a"}, {"_id": "loose", "user_id": ME},
    ]
    for name in ("agent_runs", "tool_executions", "public_threads", "visitor_sessions"):
        stored[name] = Table({"_id": "x", "agent_id": "a", "user_id": ME}, {"_id": "y", "agent_id": "b", "user_id": ME})
    _run(cleanup.delete_agent_data(agent, "a", ME))
    assert stored["attachments"].ids() == {"shared", "in-chat-of-b", "loose"}
    for name in ("agent_runs", "tool_executions", "public_threads", "visitor_sessions"):
        assert stored[name].ids() == {"y"}, name


# ── #188: a failed analysis says so ───────────────────────────────────────


def _recording(path, seconds):
    with wave.open(str(path), "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16000)
        sound.writeframes(b"\0" * 32000 * seconds)
    return str(path)


def _speech(status=200, recognition="Success"):
    body = {"RecognitionStatus": recognition, "NBest": [{"Display": "Hello"}], "Offset": 0, "Duration": 1}
    return SimpleNamespace(status_code=status, text="", json=lambda: body)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(call_audit, "AZURE_SPEECH_KEY", "key")
    monkeypatch.setattr(call_audit, "AZURE_SPEECH_REGION", "region")
    pause = asyncio.sleep
    monkeypatch.setattr(call_audit.asyncio, "sleep", lambda seconds: pause(0))


@pytest.mark.parametrize("answer", [_speech(500), _speech(429), _speech(401), _speech(recognition="Error"), OSError()])
def test_188_a_call_with_a_missing_part_is_not_analysed(monkeypatch, tmp_path, quick, answer):
    calls = []

    async def post(url, **options):
        calls.append(1)
        if len(calls) % 5 == 0 or len(calls) > 20:
            if isinstance(answer, Exception):
                raise answer
            return answer
        return _speech() if len(calls) < 5 else answer if not isinstance(answer, Exception) else _speech(500)

    monkeypatch.setattr(call_audit.HTTP_CLIENT, "post", post)
    with pytest.raises(call_audit.PartNotTranscribed):
        _run(call_audit._transcribe_with_rest_api(_recording(tmp_path / "a.wav", 200)))


def test_188_silence_and_a_short_hiccup_are_fine(monkeypatch, tmp_path, quick):
    answers = [_speech(500), _speech(recognition="NoMatch"), _speech(429)]

    async def post(url, **options):
        return answers.pop() if answers else _speech()

    monkeypatch.setattr(call_audit.HTTP_CLIENT, "post", post)
    result = _run(call_audit._transcribe_with_rest_api(_recording(tmp_path / "a.wav", 200)))
    assert "Hello" in result["transcript"]


def test_188_videos_get_no_made_up_results(monkeypatch, tmp_path):
    speech, vision = azure_speech.AzureSpeechService(), azure_vision.AzureVisionService()
    monkeypatch.setattr(speech, "_is_configured", lambda: False)
    monkeypatch.setattr(vision, "_is_configured", lambda: False)
    with pytest.raises(AnalysisFailed):
        _run(speech.transcribe_audio(_recording(tmp_path / "a.wav", 1)))
    with pytest.raises(AnalysisFailed):
        _run(vision.analyze_frames([(str(tmp_path / "frame.jpg"), 1.0)]))
    for module in (azure_speech, azure_vision, azure_openai):
        assert "[Demo" not in open(module.__file__, encoding="utf-8").read()


def test_188_one_unreadable_picture_does_not_end_the_video(monkeypatch):
    vision = azure_vision.AzureVisionService()

    async def analyze(path, timestamp):
        if path == "bad":
            raise AnalysisFailed("no")
        return {"timestamp": timestamp, "description": "A cat"}

    monkeypatch.setattr(vision, "analyze_frame", analyze)
    good, bad = _run(vision.analyze_frames([("good", 1.0), ("bad", 2.0)]))
    assert good["description"] == "A cat"
    assert bad["timestamp"] == 2.0 and "could not" in bad["description"]


# ── #205: the agent download has no source code ───────────────────────────


def test_205_the_download_holds_only_the_agent():
    path = agent_service._build_portable_agent_zip({"name": "Helper"}, "helper")
    with zipfile.ZipFile(path) as archive:
        assert sorted(archive.namelist()) == ["README.txt", "agent.json"]
        assert json.loads(archive.read("agent.json")) == {"name": "Helper"}


# ── #212, #213: the version history shows, also on Cosmos DB ──────────────


def test_212_versions_are_listed_when_the_database_cannot_sort():
    now = datetime.now(timezone.utc)
    docs = [{"version": 1, "at": now}, {"version": 3, "at": None}, {"version": 2, "at": now + timedelta(days=1)}]

    class Cursor:
        def sort(self, *order):
            raise OperationFailure("The index path corresponding to the specified order-by item is excluded.")

        async def to_list(self, length=None):
            return list(docs)

    assert [doc["version"] for doc in _run(newest_first(Cursor, "version", 2))] == [3, 2]
    assert [doc["version"] for doc in _run(newest_first(Cursor, "at"))] == [2, 1, 3]


def test_212_an_artifact_shows_its_versions_and_notes(monkeypatch):
    from nova.artifacts import service as artifacts

    note = {"artifact_id": "a", "version": 1, "title": "T", "artifact_type": "document", "content": "c",
            "change_note": "First draft", "edited_by_type": "user", "edited_by_id": "u", "edited_by_name": "Ann",
            "created_at": datetime.now(timezone.utc), "_id": ObjectId()}

    class Versions(Table):
        def find(self, query, projection=None):
            cursor = super().find(query)
            type(cursor).sort = MagicMock(side_effect=OperationFailure("no index"))
            return cursor

    monkeypatch.setattr(artifacts, "_versions_collection", lambda: Versions(note))
    monkeypatch.setattr(artifacts, "_find_artifact_or_404", AsyncMock(return_value={}))
    monkeypatch.setattr(artifacts, "_can_user_view", lambda *a: True)
    [version] = _run(artifacts.list_artifact_versions("a", "u"))
    assert version.change_note == "First draft" and version.edited_by_name == "Ann"
