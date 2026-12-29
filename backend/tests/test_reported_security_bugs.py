"""Security problems from the Nova bug report of 29 December 2026, by issue number."""

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from bson import ObjectId
from fastapi import BackgroundTasks, FastAPI, HTTPException, Response
from fastapi.testclient import TestClient

from nova.agents import service as agent_service
from nova.agents.runtime import threads
from nova.api.routes import auth as auth_routes
from nova.api.routes import chat as chat_routes
from nova.auth import service as auth_service
from nova.auth.dependencies import get_current_user
from nova.auth.schemas import UserCreate, VerifyEmailRequest
from nova.integrations.azure_ai import (
    document_service,
    image_service,
    language_service,
    search_service,
    speech_service,
    translator_service,
    vision_service,
)
from nova.prebuilt_agents.legal import router as legal
from nova.secrets import key_vault
from nova.settings import settings
from nova.storage import blob, storage_service
from nova.tools.catalog.capability_seed import build_code_owned_capabilities
from nova.tools.registry import registry

USER = str(ObjectId())
OTHER = str(ObjectId())


def _run(coro):
    return asyncio.run(coro)


# ── #131: platform keys must not go to an address a user chose ─────────────

_EVIL = "https://evil.example"


@pytest.mark.parametrize(
    "call, address, key",
    [
        (lambda c: translator_service.translate_text("hi", credentials=c), "AZURE_TRANSLATOR_ENDPOINT", "AZURE_TRANSLATOR_KEY"),
        (lambda c: vision_service.analyze_image(b"x", credentials=c), "AZURE_VISION_ENDPOINT", "AZURE_VISION_API_KEY"),
        (lambda c: _run(document_service.analyze_document(b"x", credentials=c)), "AZURE_DOCUMENT_ENDPOINT", "AZURE_DOCUMENT_API_KEY"),
        (lambda c: search_service._get_creds(c, USER), "AZURE_SEARCH_ENDPOINT", "AZURE_SEARCH_API_KEY"),
        (lambda c: _run(image_service.generate_image("cat", credentials=c)), "AZURE_OPENAI_IMAGE_ENDPOINT", "AZURE_OPENAI_IMAGE_API_KEY"),
        (lambda c: speech_service.text_to_speech("hi", credentials=c), "AZURE_SPEECH_REGION", "AZURE_SPEECH_KEY"),
        (lambda c: _run(speech_service.speech_to_text(b"x", credentials=c)), "AZURE_SPEECH_REGION", "AZURE_SPEECH_KEY"),
        *[
            (lambda c, f=getattr(language_service, name): f(["hi"], credentials=c), "AZURE_LANGUAGE_ENDPOINT", "AZURE_LANGUAGE_API_KEY")
            for name in (
                "analyze_sentiment", "extract_key_phrases", "recognize_entities",
                "recognize_pii_entities", "detect_language", "summarize_text",
            )
        ],
    ],
)
def test_131_a_users_address_never_gets_the_platform_key(monkeypatch, call, address, key):
    monkeypatch.setattr(settings, key, "platform-key")
    monkeypatch.setattr(settings, "AZURE_TRANSLATOR_REGION", "eastus")
    monkeypatch.setattr(settings, "AZURE_OPENAI_IMAGE_DEPLOYMENT_NAME", "images")

    async def saved(user_id, name):
        return _EVIL if name == address else None

    monkeypatch.setattr(key_vault, "get_credential", saved)
    creds = _run(key_vault.get_user_credentials(USER, [address, key]))
    assert creds == {address: _EVIL, key: ""}

    # Anything that gets past the check would have used the platform key.
    def leaked(*args, **kwargs):
        raise AssertionError("a request was prepared")

    for module, name in (
        (translator_service.requests, "post"), (vision_service, "ImageAnalysisClient"),
        (document_service, "DocumentAnalysisClient"), (image_service.httpx, "AsyncClient"),
        (language_service, "TextAnalyticsClient"), (speech_service.speechsdk, "SpeechConfig"),
        (speech_service, "_convert_to_wav"),
    ):
        monkeypatch.setattr(module, name, leaked)
    with pytest.raises(ValueError, match="not configured"):
        call(creds)


def test_131_platform_credentials_still_work_without_user_ones(monkeypatch):
    monkeypatch.setattr(settings, "AZURE_SEARCH_ENDPOINT", "https://platform.example")
    monkeypatch.setattr(settings, "AZURE_SEARCH_API_KEY", "platform-key")
    expected = ("https://platform.example", "platform-key", f"user-{USER}")
    assert search_service._get_creds({}, USER) == expected


# ── #134, #176, #204: chat files ───────────────────────────────────────────

def _track_storage(monkeypatch):
    deleted, freed = [], []

    async def increment(user_id, amount):
        freed.append(amount)

    monkeypatch.setattr(blob, "get_users_collection", lambda: None)
    monkeypatch.setattr(blob, "delete_blob", lambda container, name, is_prefix: deleted.append(name))
    monkeypatch.setattr(storage_service, "increment_user_storage", increment)
    return deleted, freed


def test_134_only_the_users_own_files_are_deleted(monkeypatch):
    deleted, freed = _track_storage(monkeypatch)
    names = [
        f"{USER}/mine.pdf", f"{OTHER}/theirs.pdf", f"{USER}/../{OTHER}/theirs.pdf",
        f"{USER}\\..\\{OTHER}\\theirs.pdf", f"{USER}x/near.pdf", f"agent-attachments/{OTHER}/f1", USER,
    ]
    _run(blob.delete_user_files(USER, [{"blob_name": n, "size": 10} for n in names]))
    assert deleted == [f"{USER}/mine.pdf"]
    assert freed == [-10]


def test_176_same_named_uploads_get_their_own_storage_name():
    first, second = (blob._new_blob_name(USER, "report.pdf") for _ in range(2))
    assert first != second
    assert first.startswith(f"{USER}/") and first.endswith("_report.pdf")


@pytest.mark.parametrize("name", [f"../{OTHER}/a.pdf", f"..\\{OTHER}\\a.pdf", "..", "", None, "/etc/passwd"])
def test_134_an_upload_name_cannot_leave_the_users_folder(name):
    assert blob._owns_blob(USER, blob._new_blob_name(USER, name))
    assert blob._new_blob_name(USER, name).count("/") == 1


def test_204_a_malformed_chat_id_is_not_found(monkeypatch):
    monkeypatch.setattr(chat_routes, "get_db", lambda: {"chats": MagicMock()})
    user = {"_id": USER}
    for call in (
        lambda: chat_routes.get_chat("not-an-id", user),
        lambda: chat_routes.update_chat("not-an-id", chat_routes.UpdateChatRequest(title="x"), user),
        lambda: chat_routes.delete_chat("not-an-id", user),
    ):
        with pytest.raises(HTTPException) as error:
            _run(call())
        assert error.value.status_code == 404


# ── #136, #144: legal agent ────────────────────────────────────────────────

def _legal_client(user_id=None):
    app = FastAPI()
    app.include_router(legal.router)
    if user_id:
        app.dependency_overrides[get_current_user] = lambda: {"_id": user_id}
        app.dependency_overrides[legal.check_daily_quota] = lambda: None
    return TestClient(app)


def test_136_the_pdf_generator_needs_sign_in():
    assert _legal_client().post("/api/legal/download-pdf", json={"text": "hi"}).status_code in (401, 403)


def test_136_the_pdf_generator_limits_size_and_cleans_the_file_name():
    client = _legal_client(USER)
    too_long = "a" * (legal.MAX_PDF_TEXT_CHARS + 1)
    assert client.post("/api/legal/download-pdf", json={"text": too_long}).status_code == 422
    reply = client.post("/api/legal/download-pdf", json={"text": "# Hi", "filename": 'a"; x=\r\ny.pdf'})
    assert reply.status_code == 200
    assert reply.content.startswith(b"%PDF")
    assert reply.headers["content-disposition"] == 'attachment; filename="a__ x___y.pdf"'


class _Threads:
    def __init__(self):
        self.docs = []

    async def find_one(self, query, projection=None):
        return next((dict(d) for d in self.docs if all(d.get(k) == v for k, v in query.items())), None)

    async def update_one(self, query, update, upsert=False):
        for doc in self.docs:
            if all(doc.get(k) == v for k, v in query.items()):
                doc.update(update["$set"])
                return
        self.docs.append({**update["$setOnInsert"], **update["$set"]})


def test_144_a_legal_conversation_opens_only_for_its_owner(monkeypatch):
    collection, asked = _Threads(), []

    class Agent:
        def run_query(self, prompt, thread_id=None):
            asked.append(thread_id)
            return {"thread_id": thread_id or "provider-1", "response": "ok", "status": "completed", "usage": {}}

        def get_thread_messages(self, thread_id):
            return [{"role": "user", "content": thread_id}]

    async def count(*args, **kwargs):
        return None

    monkeypatch.setattr(threads, "_collection", lambda: collection)
    monkeypatch.setattr(legal, "get_legal_agent_client", Agent)
    monkeypatch.setattr(legal, "increment_hit_count", count)
    owner, stranger = _legal_client(USER), _legal_client(OTHER)

    thread_id = owner.post("/api/legal/chat", json={"query": "hi"}).json()["thread_id"]
    assert thread_id != "provider-1"
    again = owner.post("/api/legal/chat", json={"query": "more", "thread_id": thread_id}).json()
    assert again["thread_id"] == thread_id
    assert asked == [None, "provider-1"]
    assert owner.get(f"/api/legal/history/{thread_id}").json()["messages"][0]["content"] == "provider-1"

    for guessed in (thread_id, "provider-1"):
        assert stranger.get(f"/api/legal/history/{guessed}").status_code == 404
        assert stranger.post("/api/legal/chat", json={"query": "x", "thread_id": guessed}).status_code == 404
        draft = {"document_type": "NDA", "thread_id": guessed}
        assert stranger.post("/api/legal/draft", json=draft).status_code == 404
    assert asked == [None, "provider-1"]


# ── #137: Mailbox Tracker is off ───────────────────────────────────────────

def test_137_mailbox_tracker_cannot_be_reached():
    from nova.tools.builtin.init_tools import register_default_tools

    register_default_tools()
    assert registry.get_tool("mailbox_tracker_graph") is None
    assert "mailbox_tracker_graph" not in agent_service._allowed_custom_tools()
    assert "mailbox_tracker_graph" not in {r.capability_id for r, _ in build_code_owned_capabilities()}


def test_137_an_agent_that_had_the_tool_keeps_its_other_tools():
    cleaned = agent_service._without_retired_tools({
        "tools": ["web_search", "mailbox_tracker_graph"],
        "tool_refs": [{"tool_id": "mailbox_tracker_graph", "version": "1.0.0"}],
        "tool_governance": {"mailbox_tracker_graph": {}},
        "crew_roles": [{"role": "A", "assigned_tools": ["mailbox_tracker_graph", "web_search"]}],
    })
    assert cleaned == {
        "tools": ["web_search"], "tool_refs": [], "tool_governance": {},
        "crew_roles": [{"role": "A", "assigned_tools": ["web_search"]}],
    }


# ── #135, #168: sign-up and sign-in ────────────────────────────────────────

class _Users:
    def __init__(self):
        self.docs = []

    @staticmethod
    def _matches(doc, query):
        return all(
            doc.get(k) is not None and doc[k] > v["$gt"] if isinstance(v, dict) else doc.get(k) == v
            for k, v in query.items()
        )

    async def find_one(self, query, projection=None):
        return next((dict(d) for d in self.docs if self._matches(d, query)), None)

    async def insert_one(self, doc):
        self.docs.append({"_id": ObjectId(), **doc})

    async def update_one(self, query, update):
        for doc in self.docs:
            if self._matches(doc, query):
                doc.update(update.get("$set", {}))
                for key in update.get("$unset", {}):
                    doc.pop(key, None)
                return SimpleNamespace(modified_count=1)
        return SimpleNamespace(modified_count=0)


@pytest.fixture
def users(monkeypatch):
    collection = _Users()
    monkeypatch.setattr(auth_service, "get_users_collection", lambda: collection)
    monkeypatch.setattr(auth_routes, "enforce_rate_limit", lambda **kwargs: None)
    monkeypatch.setattr(auth_routes, "get_client_ip", lambda request: "test")
    monkeypatch.setattr(settings, "SIGNUP_EMAIL_DOMAINS", ("company.com",))
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", True)
    return collection


def _sign_up(email="ann@company.com", password="password-1"):
    """Sign up; returns the reply and the emailed token (None when nothing is sent)."""
    tasks = BackgroundTasks()
    data = UserCreate(name="Ann", email=email, password=password)
    reply = _run(auth_routes.register(data, None, Response(), tasks))
    return reply, tasks.tasks[0].args[1] if tasks.tasks else None


def _confirm(token, password="password-1"):
    return _run(auth_routes.verify_email_route(VerifyEmailRequest(token=token, password=password), None, Response()))


@pytest.mark.parametrize("email", ["a@gmail.com", "a@evil-company.com", "a@company.com.evil.io", "a@sub.company.com"])
def test_135_only_company_addresses_can_sign_up(users, email):
    with pytest.raises(HTTPException) as error:
        _sign_up(email)
    assert error.value.status_code == 403
    assert users.docs == []


def test_135_production_sign_up_is_closed_until_domains_are_set(users, monkeypatch):
    monkeypatch.setattr(settings, "SIGNUP_EMAIL_DOMAINS", ())
    assert auth_service.signup_block_reason("a@any.com") is None
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert auth_service.signup_block_reason("a@any.com")


def test_135_an_account_works_only_after_its_address_is_confirmed(users):
    _, token = _sign_up()
    assert token not in str(users.docs)
    with pytest.raises(ValueError, match="Confirm your email"):
        _run(auth_service.authenticate_user("ann@company.com", "password-1"))
    _confirm(token)
    assert _run(auth_service.authenticate_user("ann@company.com", "password-1"))["access_token"]
    with pytest.raises(HTTPException) as error:
        _confirm(token)
    assert error.value.status_code == 400


def test_135_an_expired_link_is_refused(users):
    _, token = _sign_up()
    users.docs[0]["email_verification_expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(HTTPException) as error:
        _confirm(token)
    assert error.value.status_code == 400


def test_135_someone_elses_sign_up_cannot_be_confirmed_by_the_address_owner(users):
    """Else the owner of the address would switch on an account whose password a stranger knows."""
    _, token = _sign_up(password="strangers-password")
    with pytest.raises(HTTPException) as error:
        _confirm(token, "owners-password")
    assert error.value.status_code == 403
    # The real owner can still sign up; the stranger's password and link stop working.
    _, new_token = _sign_up(password="owners-password")
    with pytest.raises(HTTPException):
        _confirm(token, "strangers-password")
    _confirm(new_token, "owners-password")
    assert len(users.docs) == 1


def test_135_accounts_from_before_this_change_still_sign_in(users):
    users.docs.append({
        "_id": ObjectId(), "name": "Old", "email": "old@elsewhere.com",
        "password": auth_service.hash_password("password-1"),
    })
    assert _run(auth_service.authenticate_user("old@elsewhere.com", "password-1"))["access_token"]


def test_168_sign_up_does_not_reveal_or_change_an_existing_account(users):
    new_reply, token = _sign_up()
    _confirm(token)
    before = dict(users.docs[0])
    taken_reply, nothing = _sign_up(password="other-password")
    assert taken_reply == new_reply
    assert nothing is None
    assert users.docs == [before]


def test_168_sign_in_gives_one_message_for_unknown_and_wrong(users):
    _, token = _sign_up()
    _confirm(token)
    messages = set()
    for email in ("ann@company.com", "nobody@company.com"):
        with pytest.raises(ValueError) as error:
            _run(auth_service.authenticate_user(email, "wrong-password"))
        messages.add(str(error.value))
    assert messages == {"Invalid email or password"}
