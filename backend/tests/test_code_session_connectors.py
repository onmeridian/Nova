import asyncio
from datetime import datetime, timezone

from nova.code.store import MemoryStore, SessionRecord, TurnRecord, _session_from

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


def record():
    return SessionRecord(id="s1", owner_id="alice", workspace="w", mode="act", created_at=NOW, last_active=NOW)


def test_old_documents_load_with_defaults():
    loaded = _session_from({"_id": "s1", "owner_id": "alice", "workspace": "w", "mode": "act",
                            "created_at": NOW, "last_active": NOW})
    assert loaded.connectors == [] and loaded.outside_content is False


def test_set_and_mark_survive_a_saved_turn_and_ignore_others():
    async def go():
        store = MemoryStore()
        await store.save_session(record())
        await store.set_connectors("s1", "bob", ["x"])
        await store.mark_outside_content("s1", "bob")
        assert (await store.get_session("s1", "alice")).connectors == []
        assert (await store.get_session("s1", "alice")).outside_content is False
        await store.set_connectors("s1", "alice", ["linear"])
        await store.mark_outside_content("s1", "alice")
        await store.save_turn(TurnRecord(id="t", session_id="s1", owner_id="alice", index=0, user_text="hi", mode="act"))
        saved = await store.get_session("s1", "alice")
        assert saved.connectors == ["linear"] and saved.outside_content is True
    asyncio.run(go())
