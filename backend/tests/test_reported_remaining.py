"""The remaining problems from the Nova bug report of 29 December 2026, by issue number."""

import asyncio
import importlib.util
import io
import json
import logging
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient
from packaging.requirements import Requirement
from PIL import Image

from nova.agents import service as agent_service
from nova.api.middleware.security_headers import SecurityHeadersMiddleware
from nova.api.routes import chat as chat_routes
from nova.auth import rate_limiter
from nova.files import extractors, retrieval
from nova.files.normalizer import InputNormalizer
from nova.orchestration import graph
from nova.orchestration.steps import agent_scope, execute
from nova.settings import settings
from nova.storage import chat_messages

BACKEND = Path(__file__).resolve().parents[1]
ME = "user-1"


def _run(coro):
    return asyncio.run(coro)


# ── #177: a long chat is not limited by the size of one document ──────────


class Cursor:
    def __init__(self, docs):
        self.docs = docs

    async def to_list(self, length=None):
        return self.docs

    async def __aiter__(self):
        for doc in self.docs:
            yield doc


class Table:
    def __init__(self):
        self.docs = []

    @staticmethod
    def _fits(doc, query):
        return all(doc.get(k) in v["$in"] if isinstance(v, dict) else doc.get(k) == v for k, v in query.items())

    def find(self, query, projection=None):
        # Newest first, because a database promises no order
        return Cursor([dict(d) for d in reversed(self.docs) if self._fits(d, query)])

    async def find_one(self, query, projection=None):
        return next((dict(d) for d in self.docs if self._fits(d, query)), None)

    async def update_one(self, query, update):
        doc = next((d for d in self.docs if self._fits(d, query)), None)
        if doc is not None:
            doc.update(update.get("$set", {}))
            for key, amount in update.get("$inc", {}).items():
                doc[key] = doc.get(key, 0) + amount
            for key in update.get("$pop", {}):
                doc[key] = doc.get(key, [])[:-1]
        return SimpleNamespace(matched_count=int(doc is not None))

    async def find_one_and_update(self, query, update, projection=None, return_document=None):
        await self.update_one(query, update)
        return await self.find_one(query)

    async def insert_many(self, docs):
        self.docs += [{"_id": ObjectId(), **doc} for doc in docs]

    async def delete_many(self, query):
        self.docs = [d for d in self.docs if not self._fits(d, query)]

    async def delete_one(self, query):
        await self.delete_many(query)
        return SimpleNamespace(deleted_count=1)


@pytest.fixture
def chat(monkeypatch):
    db = {"chats": Table(), "chat_messages": Table()}
    oid = ObjectId()
    db["chats"].docs.append({
        "_id": oid, "user_id": ME, "title": "Old chat",
        "messages": [{"role": "user", "content": "old 1"}, {"role": "assistant", "content": "old 2"}],
    })
    for module in (chat_routes, agent_service):
        monkeypatch.setattr(module, "get_db", lambda: db)
    monkeypatch.setattr(chat_routes, "_chat_history_collection", lambda: db["chats"])
    return SimpleNamespace(db=db, id=str(oid), oid=oid)


def _texts(chat):
    stored = _run(chat.db["chats"].find_one({"_id": chat.oid}))
    return [m["content"] for m in _run(chat_messages.read(chat.db, stored))]


def test_177_new_messages_leave_the_chat_document_alone(chat):
    for number in range(3, 6):
        assert _run(chat_messages.append(
            chat.db, chat.oid, ME, [{"content": f"new {number}"}, {"content": f"answer {number}"}], {"updated_at": "now"}))
    assert _texts(chat) == ["old 1", "old 2", "new 3", "answer 3", "new 4", "answer 4", "new 5", "answer 5"]
    document = chat.db["chats"].docs[0]
    assert len(document["messages"]) == 2 and document["updated_at"] == "now"
    assert _run(chat_messages.counts(chat.db, [document], ME)) == {chat.id: 8}


def test_177_removing_messages_reaches_back_into_the_old_ones(chat):
    _run(chat_messages.append(chat.db, chat.oid, ME, [{"content": "new"}], {}))
    assert _run(chat_messages.remove_last(chat.db, chat.oid, ME, 2, "now"))
    assert _texts(chat) == ["old 1"]
    # Numbers are not used twice, so a message added now still comes last
    _run(chat_messages.append(chat.db, chat.oid, ME, [{"content": "again"}], {}))
    assert _texts(chat) == ["old 1", "again"]


def test_177_nobody_writes_to_a_chat_of_someone_else(chat):
    assert not _run(chat_messages.append(chat.db, chat.oid, "stranger", [{"content": "x"}], {}))
    assert not _run(chat_messages.remove_last(chat.db, chat.oid, "stranger", 1, "now"))
    assert _texts(chat) == ["old 1", "old 2"] and not chat.db["chat_messages"].docs


def test_177_deleting_a_chat_deletes_its_messages(chat, monkeypatch):
    monkeypatch.setattr(chat_routes, "delete_chat_data", AsyncMock())
    _run(chat_messages.append(chat.db, chat.oid, ME, [{"content": "new"}], {}))
    _run(chat_routes.delete_chat(chat.id, {"_id": ME}))
    assert not chat.db["chats"].docs and not chat.db["chat_messages"].docs


# ── #180: SQL databases outlive the container ─────────────────────────────


@pytest.mark.parametrize("env, mode", [
    ({}, ""),
    ({"BLOB_CONNECTION_STRING": "UseDevelopmentStorage=true"}, "blob"),
    ({"BLOB_CONNECTION_STRING": "UseDevelopmentStorage=true", "NOVA_SHARED_FILES": "off"}, "off"),
    ({"NOVA_SHARED_FILES": "local"}, "local"),
])
def test_180_files_go_to_blob_storage_when_there_is_one(env, mode):
    script = ("import dotenv, os; dotenv.load_dotenv = lambda *a, **k: False\n"
              "from nova.settings import settings; print('mode=' + settings.NOVA_SHARED_FILES)")
    import os
    clean = {k: v for k, v in os.environ.items() if k not in ("BLOB_CONNECTION_STRING", "NOVA_SHARED_FILES")}
    out = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, env={**clean, **env}, capture_output=True, text=True)
    assert f"mode={mode}" in out.stdout.splitlines(), out.stderr[-500:]


# ── #124: security headers ────────────────────────────────────────────────


def _headers(path="/x", https_only=True):
    app = FastAPI()

    @app.get("/x")
    def plain():
        return {}

    @app.get("/own")
    def own():
        return Response("x", headers={"X-Frame-Options": "SAMEORIGIN"})

    app.add_middleware(SecurityHeadersMiddleware, https_only=https_only)
    return TestClient(app).get(path).headers


def test_124_every_answer_carries_the_security_headers():
    for path in ("/x", "/missing"):
        headers = _headers(path)
        assert headers["strict-transport-security"].startswith("max-age=31536000")
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
        assert headers["x-frame-options"] == "DENY"
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] and headers["permissions-policy"]


def test_124_routes_keep_their_own_and_development_stays_usable():
    assert _headers("/own")["x-frame-options"] == "SAMEORIGIN"
    assert "strict-transport-security" not in _headers(https_only=False)
    assert "content-security-policy" not in _headers("/docs")


# ── #150: one sign-in limit for everybody behind an unknown gateway ───────


@pytest.mark.parametrize("env, networks, warned", [
    ("production", [], True), ("production", ["not-an-address"], True),
    ("production", ["10.0.0.0/16"], False), ("development", [], False),
])
def test_150_the_live_site_warns_about_a_missing_gateway_range(monkeypatch, caplog, env, networks, warned):
    monkeypatch.setattr(settings, "APP_ENV", env)
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_CIDRS", networks)
    with caplog.at_level(logging.WARNING, logger=rate_limiter.logger.name):
        rate_limiter.warn_about_proxies()
    assert any("one sign-in limit" in r.getMessage() for r in caplog.records) is warned


# ── #192: the same packages at every build ────────────────────────────────


def _requirements(name):
    lines = (BACKEND / name).read_text(encoding="utf-8").splitlines()
    return [Requirement(line.split(" #")[0]) for line in lines if line.strip() and not line.startswith("#")]


def test_192_every_package_has_one_exact_version():
    pinned = {re.sub(r"[-_.]+", "-", r.name).lower(): r for r in _requirements("requirements.txt")}
    loose = [name for name, r in pinned.items() if [s.operator for s in r.specifier] != ["=="]]
    assert not loose
    for wanted in _requirements("requirements.in"):
        found = pinned[re.sub(r"[-_.]+", "-", wanted.name).lower()]
        version = next(iter(found.specifier)).version
        assert wanted.specifier.contains(version, prereleases=True), f"{wanted} does not allow {version}"


# ── #208: the API guide describes the API ─────────────────────────────────


def test_208_the_api_guide_is_up_to_date():
    spec = importlib.util.spec_from_file_location("make_api_reference", BACKEND / "scripts" / "make_api_reference.py")
    guide = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guide)
    from main import app

    schema = app.openapi()
    written = guide.GUIDE.read_text(encoding="utf-8")
    assert written == guide.build(schema), "Run: python scripts/make_api_reference.py"
    known = set(schema["paths"]) | set(guide.sockets())
    flows = (BACKEND / "docs" / "FRONTEND_INTEGRATION.md").read_text(encoding="utf-8")
    named = re.findall(r"(?:GET|POST|PUT|PATCH|DELETE) (/api/[^\s`?]+)", flows)
    assert len(named) > 10 and not [path for path in named if path not in known]


# ── #105, #211, #130: attached documents ──────────────────────────────────


def test_105_hosted_models_get_more_of_the_documents(monkeypatch):
    for provider, limit in (("azure_openai", retrieval.HOSTED_CONTEXT_LIMIT), ("ollama", retrieval.CONTEXT_LIMIT)):
        monkeypatch.setattr(retrieval, "get_llm_provider", lambda provider=provider: provider)
        assert retrieval.context_limit() == limit
    assert retrieval.HOSTED_CONTEXT_LIMIT > retrieval.CONTEXT_LIMIT


def test_105_the_model_is_told_how_many_files_there_are():
    files = [{"filename": f"{n}.pdf", "text": f"text {n}", "extraction_status": "ok"} for n in "abc"]
    assert "There are 3 files: a.pdf, b.pdf, c.pdf" in InputNormalizer.render_attachment_block(files)
    assert "There are" not in InputNormalizer.render_attachment_block(files[:1])


def test_211_the_scope_check_sees_the_attached_documents(monkeypatch):
    asked = []

    def model(**options):
        asked.append(json.loads(options["messages"][1]["content"]))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"in_scope": true}'))])

    monkeypatch.setattr(agent_scope, "model_completion", model)
    block = InputNormalizer.render_attachment_block([
        {"filename": "leave-policy.pdf", "text": "Annual leave is 20 days. " * 500, "extraction_status": "ok"},
        {"filename": "travel.pdf", "text": "Book trains first.", "extraction_status": "ok"},
    ])
    state = {"blueprint": {"system_prompt": "Compare vendor quotations"}, "attachment_context": block}
    assert agent_scope.scope_block(state, "How many days of leave do I get?", "") is None
    documents = asked[0]["attached_documents"]
    assert "leave-policy.pdf" in documents[0] and "travel.pdf" in documents[1]
    assert all(len(text) <= 700 for text in documents)


def test_130_every_step_reads_its_own_file():
    paths = ["/app/uploads/u/id-1.pdf", "/app/uploads/u/id-2.pdf"]
    names = execute._uploaded_names(paths, [
        {"file_id": "id-1", "filename": "Invoice.pdf"}, {"file_id": "id-2", "filename": "Contract.pdf"}])
    context = {"uploaded_names": names}
    named = {"task": "Read contract.pdf", "resolved_input": {}}
    assert execute._file_for_step(named, paths, context) == paths[1]
    assert execute._file_for_step({"task": "Read the other file"}, paths, context) == paths[0]


def test_130_a_step_reads_only_attached_files():
    step = {"task": "Read it", "resolved_input": {"file_path": "/etc/passwd"}}
    assert execute._file_for_step(step, ["/app/uploads/u/id-1.pdf"], {}) == "/app/uploads/u/id-1.pdf"
    assert execute._file_for_step(step, [], {}) == ""


# ── #111, #217, #126: messages people can use ─────────────────────────────


def test_111_checker_signals_have_a_plain_sentence():
    assert set(graph.CHECK_FAILED_MESSAGES) == {"RETRY_REQUIRED", "VALIDATOR_FAILED"}
    assert not re.search(r"RETRY|VALIDATOR|blueprint", " ".join(graph.CHECK_FAILED_MESSAGES.values()))


def test_217_the_purpose_typed_at_creation_is_the_description():
    agent = {"_id": ObjectId(), "agent_id": "a", "agent_kind": "custom", "user_id": ME, "name": "Helper", "user_intent": "Answers leave questions"}
    assert agent_service.serialize_agent(agent, ME)["description"] == "Answers leave questions"
    assert agent_service.serialize_agent({**agent, "description": "Own"}, ME)["description"] == "Own"


def _picture(kind, size=(20, 10)):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, format=kind)
    return out.getvalue()


@pytest.fixture
def no_vision_keys(monkeypatch):
    monkeypatch.setattr("nova.integrations.azure_ai.credentials.resolve_credentials", lambda creds, *names: [None] * len(names))
    monkeypatch.delenv("OLLAMA_VISION_MODEL", raising=False)
    sent = []

    async def answer(messages, **options):
        sent.append((messages, options))
        return "A red box. [Text found in image] STOP", {}

    monkeypatch.setattr("nova.llm.openai_service.generate_chat_completion", answer)
    return sent


@pytest.mark.parametrize("kind, sent_as", [("PNG", "png"), ("JPEG", "jpeg"), ("BMP", "png"), ("TIFF", "png")])
def test_126_the_ai_model_reads_images_without_azure_vision(monkeypatch, no_vision_keys, kind, sent_as):
    monkeypatch.setattr("nova.llm.settings.get_llm_provider", lambda: "azure_openai")
    result = _run(extractors._read_image_with_model(_picture(kind), "sign", 5000))
    assert result["status"] == extractors.STATUS_OK and "STOP" in result["text"]
    assert no_vision_keys[0][0][0]["images"][0].startswith(f"data:image/{sent_as};base64,")


def test_126_a_text_only_model_says_so_instead_of_guessing(monkeypatch, no_vision_keys):
    monkeypatch.setattr("nova.llm.settings.get_llm_provider", lambda: "ollama")
    result = _run(extractors._read_image_with_model(_picture("PNG"), "sign.png", 5000))
    assert result["error"] == extractors.IMAGE_READING_OFF and not no_vision_keys
