"""Permission, ownership, versioning, and independence tests for Nova Artifacts."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from fastapi import HTTPException
from pydantic import ValidationError

from nova.api.routes import artifacts as artifact_routes
from nova.api.routes import chat as chat_routes
from nova.artifacts import service as artifact_service
from nova.artifacts.schemas import (
    ArtifactCreateRequest,
    ArtifactModeUpdateRequest,
    ArtifactShareRequest,
    ArtifactUpdateRequest,
)


class _FakeCursor:
    def __init__(self, docs: list[dict]):
        self._docs = list(docs)

    def sort(self, field: str, direction: int):
        self._docs.sort(key=lambda d: d.get(field) or "", reverse=direction < 0)
        return self

    async def to_list(self, length: int = 200):
        return [dict(d) for d in self._docs[:length]]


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
            if "$ne" in expected and val == expected["$ne"]:
                return False
        else:
            val = doc.get(key)
            if val != expected and not (isinstance(val, list) and expected in val):
                return False
    return True


class _FakeCollection:
    def __init__(self):
        self.docs: list[dict] = []

    async def insert_one(self, document: dict):
        doc = dict(document)
        doc.setdefault("_id", ObjectId())
        self.docs.append(doc)
        return SimpleNamespace(inserted_id=doc["_id"])

    async def find_one(self, query: dict):
        for doc in self.docs:
            if _matches(doc, query):
                return dict(doc)
        return None

    def find(self, query: dict, projection=None):
        return _FakeCursor([d for d in self.docs if _matches(d, query)])

    async def find_one_and_update(self, query: dict, update: dict, return_document=None):
        for doc in self.docs:
            if _matches(doc, query):
                for k, v in (update.get("$set") or {}).items():
                    doc[k] = v
                for k, inc in (update.get("$inc") or {}).items():
                    doc[k] = (doc.get(k) or 0) + inc
                return dict(doc)
        return None

    async def delete_one(self, query: dict):
        for i, doc in enumerate(self.docs):
            if _matches(doc, query):
                self.docs.pop(i)
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    async def delete_many(self, query: dict):
        kept = [d for d in self.docs if not _matches(d, query)]
        removed = len(self.docs) - len(kept)
        self.docs = kept
        return SimpleNamespace(deleted_count=removed)


def _fake_request():
    return SimpleNamespace(
        headers={"host": "nova.test"},
        url=SimpleNamespace(scheme="https"),
        base_url="https://nova.test/",
    )


def _setup_fake_db(monkeypatch):
    db = {
        "artifacts": _FakeCollection(),
        "artifact_versions": _FakeCollection(),
        "chats": _FakeCollection(),
        "chat_messages": _FakeCollection(),
    }

    class _FakeDB:
        def __getitem__(self, name: str):
            return db[name]

    fake_db = _FakeDB()
    monkeypatch.setattr(artifact_service, "get_db", lambda: fake_db)
    monkeypatch.setattr(chat_routes, "get_db", lambda: fake_db)
    return db


USER_A = {"_id": "user-a", "name": "Alice", "email": "alice@example.com"}
USER_B = {"_id": "user-b", "name": "Bob", "email": "bob@example.com"}


USER_C = {"_id": "user-c", "name": "Cara", "email": "cara@example.com"}


def _run(coro):
    return asyncio.run(coro)


def _share(artifact, *emails):
    return _run(
        artifact_routes.share_artifact_endpoint(
            artifact.artifact_id, ArtifactShareRequest(shared_with=list(emails)), _fake_request(), USER_A
        )
    )


@pytest.mark.parametrize("artifact_type", ["document", "report", "table", "code", "page"])
def test_user_can_publish_every_artifact_type(monkeypatch, artifact_type):
    _setup_fake_db(monkeypatch)
    created = _run(
        artifact_routes.create_user_artifact(
            ArtifactCreateRequest(
                title=f"Sample {artifact_type}",
                artifact_type=artifact_type,
                content=f"Content for {artifact_type}",
                mode="read_only",
            ),
            _fake_request(),
            USER_A,
        )
    )
    assert created.artifact_type == artifact_type
    assert created.owner_type == "user"
    assert created.owner_id == "user-a"
    assert created.owner_name == "Alice"
    assert created.manager_user_id == "user-a"
    assert created.status == "published"
    assert created.current_version == 1
    assert created.can_manage is True
    assert created.can_edit is True
    assert created.share_url.endswith(f"/artifacts/shared/{created.share_token}")


def test_agent_publishes_artifact_with_agent_owner_and_user_manager(monkeypatch):
    _setup_fake_db(monkeypatch)

    async def fake_accessible_agent(agent_id, user_id, include_inactive_owner=False):
        assert user_id == "user-a"
        return {
            "agent_id": "agt-research-1",
            "name": "Research Analyst",
            "agent_kind": "custom",
            "user_id": "user-a",
        }

    monkeypatch.setattr(artifact_routes, "get_accessible_agent", fake_accessible_agent)

    created = _run(
        artifact_routes.create_agent_artifact(
            "agt-research-1",
            ArtifactCreateRequest(
                title="Q4 Report",
                artifact_type="report",
                content="# Summary",
                mode="read_only",
            ),
            _fake_request(),
            USER_A,
        )
    )

    assert created.owner_type == "agent"
    assert created.owner_id == "agt-research-1"
    assert created.owner_name == "Research Analyst"
    assert created.manager_user_id == "user-a"
    assert created.can_manage is True

    _share(created, "bob@example.com")

    # Another user sees the agent as owner and cannot manage it
    as_bob = _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_B))
    assert as_bob.owner_type == "agent"
    assert as_bob.owner_name == "Research Analyst"
    assert as_bob.can_manage is False
    assert as_bob.can_edit is False


def test_editable_allows_others_preserves_owner_and_records_versions(monkeypatch):
    _setup_fake_db(monkeypatch)
    created = _run(
        artifact_routes.create_user_artifact(
            ArtifactCreateRequest(
                title="Shared Spec",
                artifact_type="document",
                content="v1 body",
                mode="editable",
            ),
            _fake_request(),
            USER_A,
        )
    )

    _share(created, "bob@example.com")
    edited = _run(
        artifact_routes.edit_artifact(
            created.artifact_id,
            ArtifactUpdateRequest(content="v2 body by Bob", change_note="Added details"),
            _fake_request(),
            USER_B,
        )
    )

    # Owner must never change when edited by another user
    assert edited.owner_type == "user"
    assert edited.owner_name == "Alice"
    as_owner = _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_A))
    assert as_owner.owner_id == "user-a"
    assert as_owner.manager_user_id == "user-a"
    assert edited.current_version == 2
    assert edited.last_edited_by_id == "user-b"
    assert edited.last_edited_by_name == "Bob"

    versions = _run(artifact_routes.get_artifact_versions_endpoint(created.artifact_id, USER_A))
    assert [v.version for v in versions] == [2, 1]
    assert versions[0].edited_by_id == "user-b"
    assert versions[0].edited_by_name == "Bob"
    assert versions[0].change_note == "Added details"
    assert versions[0].created_at
    assert versions[1].edited_by_id == "user-a"
    assert versions[1].content == "v1 body"


def test_read_only_blocks_other_editors_but_allows_owner_mode_toggle(monkeypatch):
    _setup_fake_db(monkeypatch)
    created = _run(
        artifact_routes.create_user_artifact(
            ArtifactCreateRequest(
                title="Locked Policy",
                artifact_type="document",
                content="Initial text",
                mode="read_only",
            ),
            _fake_request(),
            USER_A,
        )
    )

    _share(created, "bob@example.com")

    # Other user can view but cannot edit
    viewed = _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_B))
    assert viewed.content == "Initial text"
    assert viewed.can_edit is False

    with pytest.raises(HTTPException) as exc:
        _run(
            artifact_routes.edit_artifact(
                created.artifact_id,
                ArtifactUpdateRequest(content="Unauthorized edit"),
                _fake_request(),
                USER_B,
            )
        )
    assert exc.value.status_code == 403

    # Owner switches mode to editable -> Bob can now edit
    toggled = _run(
        artifact_routes.update_artifact_mode(
            created.artifact_id,
            ArtifactModeUpdateRequest(mode="editable"),
            _fake_request(),
            USER_A,
        )
    )
    assert toggled.mode == "editable"

    bob_edit = _run(
        artifact_routes.edit_artifact(
            created.artifact_id,
            ArtifactUpdateRequest(content="Approved edit"),
            _fake_request(),
            USER_B,
        )
    )
    assert bob_edit.current_version == 2
    assert bob_edit.owner_name == "Alice"


def test_only_owner_can_change_mode_share_unpublish_publish_or_delete(monkeypatch):
    _setup_fake_db(monkeypatch)
    created = _run(
        artifact_routes.create_user_artifact(
            ArtifactCreateRequest(title="Board Deck", artifact_type="page", content="Deck"),
            _fake_request(),
            USER_A,
        )
    )

    for call in (
        lambda: artifact_routes.update_artifact_mode(
            created.artifact_id, ArtifactModeUpdateRequest(mode="editable"), _fake_request(), USER_B
        ),
        lambda: artifact_routes.share_artifact_endpoint(
            created.artifact_id, ArtifactShareRequest(rotate_token=True), _fake_request(), USER_B
        ),
        lambda: artifact_routes.unpublish_artifact_endpoint(
            created.artifact_id, _fake_request(), USER_B
        ),
        lambda: artifact_routes.publish_artifact_endpoint(
            created.artifact_id, _fake_request(), USER_B
        ),
        lambda: artifact_routes.delete_artifact_endpoint(created.artifact_id, USER_B),
    ):
        with pytest.raises(HTTPException) as exc:
            _run(call())
        assert exc.value.status_code == 403

    # Owner unpublishes -> non-owner can no longer view or open share link
    _run(artifact_routes.unpublish_artifact_endpoint(created.artifact_id, _fake_request(), USER_A))
    with pytest.raises(HTTPException) as exc:
        _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_B))
    assert exc.value.status_code == 404

    with pytest.raises(HTTPException) as exc:
        _run(artifact_routes.get_shared_artifact(created.share_token, _fake_request(), None))
    assert exc.value.status_code == 404

    # Owner can still view unpublished artifact and re-publish + rotate share token
    still_visible = _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_A))
    assert still_visible.status == "unpublished"

    shared = _run(
        artifact_routes.share_artifact_endpoint(
            created.artifact_id,
            ArtifactShareRequest(rotate_token=True, shared_with=["bob@example.com"]),
            _fake_request(),
            USER_A,
        )
    )
    assert shared.status == "published"
    assert shared.share_token != created.share_token
    assert shared.shared_with == ["bob@example.com"]

    with pytest.raises(HTTPException) as exc:
        _run(artifact_routes.get_shared_artifact(created.share_token, _fake_request(), None))
    assert exc.value.status_code == 404

    opened = _run(artifact_routes.get_shared_artifact(shared.share_token, _fake_request(), None))
    assert opened.artifact_id == created.artifact_id

    # Owner deletes permanently
    resp = _run(artifact_routes.delete_artifact_endpoint(created.artifact_id, USER_A))
    assert resp.status_code == 204
    with pytest.raises(HTTPException) as exc:
        _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_A))
    assert exc.value.status_code == 404


def test_update_schema_forbids_ownership_and_mode_tampering():
    with pytest.raises(ValidationError):
        ArtifactUpdateRequest.model_validate({"content": "hi", "owner_id": "attacker"})
    with pytest.raises(ValidationError):
        ArtifactUpdateRequest.model_validate({"content": "hi", "manager_user_id": "attacker"})
    with pytest.raises(ValidationError):
        ArtifactUpdateRequest.model_validate({"content": "hi", "mode": "editable"})


def test_artifact_remains_available_after_source_chat_is_deleted(monkeypatch):
    db = _setup_fake_db(monkeypatch)
    chat_oid = ObjectId()
    owner_oid = ObjectId()
    user_with_oid = {"_id": owner_oid, "name": "Alice", "email": "alice@example.com"}

    _run(
        db["chats"].insert_one({
            "_id": chat_oid,
            "user_id": owner_oid,
            "messages": [{"role": "assistant", "content": "Generated report"}],
            "created_at": datetime.now(timezone.utc),
        })
    )

    artifact = _run(
        artifact_routes.create_user_artifact(
            ArtifactCreateRequest(
                title="Independent Report",
                artifact_type="report",
                content="Generated report",
                mode="read_only",
                source_chat_id=str(chat_oid),
            ),
            _fake_request(),
            user_with_oid,
        )
    )

    # Delete the source chat
    monkeypatch.setattr(chat_routes, "delete_chat_data", AsyncMock())
    deleted = _run(chat_routes.delete_chat(str(chat_oid), user_with_oid))
    assert deleted["status"] == "deleted"
    assert _run(db["chats"].find_one({"_id": chat_oid})) is None

    # Artifact and its version history remain completely intact and openable
    still_there = _run(artifact_routes.get_artifact_detail(artifact.artifact_id, _fake_request(), user_with_oid))
    assert still_there.title == "Independent Report"
    assert still_there.content == "Generated report"

    via_share = _run(artifact_routes.get_shared_artifact(artifact.share_token, _fake_request(), None))
    assert via_share.artifact_id == artifact.artifact_id

    versions = _run(artifact_routes.get_artifact_versions_endpoint(artifact.artifact_id, user_with_oid))
    assert len(versions) == 1


def _publish(mode="editable"):
    return _run(
        artifact_routes.create_user_artifact(
            ArtifactCreateRequest(title="Salaries", content="secret", mode=mode), _fake_request(), USER_A
        )
    )


def _list(user, scope):
    return _run(artifact_routes.list_artifacts(_fake_request(), scope=scope, artifact_type=None, current_user=user))


def test_an_artifact_is_hidden_from_people_it_is_not_shared_with(monkeypatch):
    _setup_fake_db(monkeypatch)
    created = _publish()
    _share(created, "Bob@Example.com")

    for call in (
        lambda: artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_C),
        lambda: artifact_routes.edit_artifact(
            created.artifact_id, ArtifactUpdateRequest(content="hacked"), _fake_request(), USER_C
        ),
        lambda: artifact_routes.get_artifact_versions_endpoint(created.artifact_id, USER_C),
        lambda: artifact_routes.get_artifact_version_endpoint(created.artifact_id, 1, USER_C),
    ):
        with pytest.raises(HTTPException) as exc:
            _run(call())
        assert exc.value.status_code == 404
    assert _list(USER_C, "shared") == []
    assert _list(USER_C, "all") == []
    assert [a.artifact_id for a in _list(USER_B, "shared")] == [created.artifact_id]
    assert [a.artifact_id for a in _list(USER_B, "all")] == [created.artifact_id]


def test_removing_someone_from_the_list_ends_their_access(monkeypatch):
    _setup_fake_db(monkeypatch)
    created = _publish()
    _share(created, "bob@example.com")
    _share(created)
    with pytest.raises(HTTPException) as exc:
        _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_B))
    assert exc.value.status_code == 404


def test_recipients_do_not_see_the_share_link_other_recipients_or_account_ids(monkeypatch):
    _setup_fake_db(monkeypatch)
    created = _publish()
    _share(created, "bob@example.com", "cara@example.com")
    seen = _run(artifact_routes.get_artifact_detail(created.artifact_id, _fake_request(), USER_B))
    assert (seen.share_token, seen.share_url, seen.shared_with) == ("", "", [])
    assert (seen.owner_id, seen.manager_user_id, seen.last_edited_by_id) == ("", "", "")


def test_the_share_link_lets_a_stranger_read_but_not_edit(monkeypatch):
    _setup_fake_db(monkeypatch)
    created = _publish()
    seen = _run(artifact_routes.get_shared_artifact(created.share_token, _fake_request(), USER_C))
    assert seen.content == "secret"
    assert seen.can_edit is False
    assert seen.owner_id == ""
