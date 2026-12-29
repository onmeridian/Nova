import asyncio
import json
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

from nova.code import store as store_mod
from nova.code.store import (
    MAX_DOC_BYTES,
    MemoryStore,
    MongoStore,
    SessionRecord,
    TurnRecord,
    get_store,
    prepare_turn_document,
    set_store,
)

T0 = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    def sort(self, key, direction=1):
        self.docs = sorted(self.docs, key=lambda d: d[key], reverse=direction == -1)
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    async def to_list(self, length=None):
        return list(self.docs)


def _match(doc, query):
    for key, want in query.items():
        if isinstance(want, dict) and "$gte" in want:
            if doc.get(key) is None or doc[key] < want["$gte"]:
                return False
        elif doc.get(key) != want:
            return False
    return True


class FakeCollection:
    def __init__(self, fail=False, name="c"):
        self.docs = {}
        self.indexes = []
        self.fail = fail
        self.name = name

    def _check(self):
        if self.fail:
            if isinstance(self.fail, int) and self.fail is not True:
                self.fail -= 1
            raise RuntimeError("cosmos down")

    async def index_information(self):
        self._check()
        return {"_id_": {"key": [("_id", 1)]}}

    async def create_index(self, keys, **options):
        self._check()
        self.indexes.append((keys, options))

    async def replace_one(self, query, doc, upsert=False):
        self._check()
        self.docs[doc["_id"]] = dict(doc)

    async def find_one(self, query):
        self._check()
        return next((dict(d) for d in self.docs.values() if _match(d, query)), None)

    def find(self, query):
        self._check()
        return _Cursor([dict(d) for d in self.docs.values() if _match(d, query)])

    async def update_one(self, query, update):
        self._check()
        for d in self.docs.values():
            if _match(d, query):
                d.update(update.get("$set", {}))
                for key, n in update.get("$inc", {}).items():
                    d[key] = d.get(key, 0) + n

    async def delete_many(self, query):
        self._check()
        gone = [k for k, d in self.docs.items() if _match(d, query)]
        for k in gone:
            del self.docs[k]

        class R:
            deleted_count = len(gone)
        return R()


class FakeDb(dict):
    def __init__(self, fail=False):
        super().__init__(code_sessions=FakeCollection(fail, "code_sessions"), code_turns=FakeCollection(fail, "code_turns"))


def session(i=1, owner="u1", minutes=0):
    t = T0 + timedelta(minutes=minutes)
    return SessionRecord(id=f"cs_{i}", owner_id=owner, workspace="repo", mode="act", created_at=t, last_active=t)


def turn(index, sid="cs_1", **extra):
    base = dict(id=f"t{index}", session_id=sid, owner_id="u1", index=index, user_text=f"do {index}", mode="act",
                messages=[{"role": "user", "content": f"do {index}"}], events=[], stop_reason="completed",
                tokens=10, checkpoint_id=None, started_at=T0, ended_at=T0)
    base.update(extra)
    return TurnRecord(**base)


class ContractMixin:
    def make(self):
        raise NotImplementedError

    def test_sessions_are_owner_only_and_newest_first(self):
        s = self.make()
        for i in range(55):
            run(s.save_session(session(i, minutes=i)))
        run(s.save_session(session(99, owner="u2")))
        self.assertIsNone(run(s.get_session("cs_1", "other")))
        self.assertEqual(run(s.get_session("cs_1", "u1")).workspace, "repo")
        listed = run(s.list_sessions("u1"))
        self.assertEqual(len(listed), 50)
        self.assertEqual(listed[0].id, "cs_54")

    def test_turns_are_ordered_and_deleted_from_an_index(self):
        s = self.make()
        for i in (2, 0, 3, 1):
            run(s.save_turn(turn(i)))
        self.assertEqual([t.index for t in run(s.list_turns("cs_1"))], [0, 1, 2, 3])
        self.assertEqual(run(s.delete_turns_from("cs_1", 2)), 2)
        self.assertEqual([t.index for t in run(s.list_turns("cs_1"))], [0, 1])

    def test_save_turn_replaces_by_id(self):
        s = self.make()
        run(s.save_turn(turn(0, stop_reason="interrupted")))
        run(s.save_turn(turn(0)))
        turns = run(s.list_turns("cs_1"))
        self.assertEqual((len(turns), turns[0].stop_reason), (1, "completed"))


class MemoryStoreTests(ContractMixin, unittest.TestCase):
    def make(self):
        return MemoryStore()


class MongoStoreTests(ContractMixin, unittest.TestCase):
    def make(self):
        self.db = FakeDb()
        return MongoStore(lambda: self.db)

    def test_expires_at_is_seven_days_after_activity(self):
        s = self.make()
        run(s.save_session(session(1)))
        doc = self.db["code_sessions"].docs["cs_1"]
        self.assertEqual(doc["expires_at"], T0 + timedelta(days=7))
        run(s.touch("cs_1"))
        doc = self.db["code_sessions"].docs["cs_1"]
        self.assertGreater(doc["last_active"], T0)
        self.assertEqual(doc["expires_at"], doc["last_active"] + timedelta(days=7))

    def test_indexes_include_ttl(self):
        s = self.make()
        run(s.list_turns("cs_1"))
        for name in ("code_sessions", "code_turns"):
            ttl = [o for k, o in self.db[name].indexes if k == "expires_at" or k == [("expires_at", 1)]]
            self.assertTrue(ttl and ttl[0].get("expireAfterSeconds") == 0, name)


class TrimTests(unittest.TestCase):
    def test_huge_turn_is_trimmed_under_the_limit(self):
        messages = [{"role": "user", "content": "build it"},
                    {"role": "assistant", "content": None, "tool_calls": [
                        {"id": "c1", "type": "function",
                         "function": {"name": "write_file", "arguments": json.dumps({"path": "a", "content": "x" * 5_000_000})}}]}]
        messages += [{"role": "tool", "tool_call_id": f"c{i}", "content": "y" * 20_000} for i in range(300)]
        doc = prepare_turn_document(turn(0, messages=messages))
        size = len(json.dumps(doc, default=str).encode())
        self.assertLessEqual(size, MAX_DOC_BYTES)
        self.assertIn("[trimmed for storage]", json.dumps(doc, default=str))
        self.assertEqual(doc["messages"][0], {"role": "user", "content": "build it"})

    def test_events_trim_tool_output(self):
        events = [{"type": "tool.output", "payload": {"call_id": "c1", "text": "a" * 30_000 + "b" * 20_000}},
                  {"type": "approval.request", "payload": {"diff": "d", "before": "x", "after": "y"}}]
        doc = prepare_turn_document(turn(0, events=events))
        text = doc["events"][0]["payload"]["text"]
        self.assertTrue(text.startswith("[output trimmed]"))
        self.assertTrue(text.endswith("b" * 20_000))
        self.assertNotIn("a", text.replace("[output trimmed]", ""))
        self.assertEqual(doc["events"][1]["payload"], {"diff": "d"})

    def test_untrimmable_turn_drops_messages(self):
        original = store_mod.MAX_DOC_BYTES
        store_mod.MAX_DOC_BYTES = 2_000
        try:
            doc = prepare_turn_document(turn(0, user_text="z" * 3_000))
        finally:
            store_mod.MAX_DOC_BYTES = original
        self.assertEqual((doc["messages"], doc["history_lost"]), ([], True))


class FallbackTests(unittest.TestCase):
    def tearDown(self):
        set_store(None)

    def test_mongo_failure_falls_back_to_memory(self):
        set_store(MongoStore(lambda: FakeDb(fail=True)))
        s = get_store()
        run(s.save_session(session(1)))  # fails on Mongo, lands in memory
        self.assertEqual(run(get_store().get_session("cs_1", "u1")).id, "cs_1")

    def test_store_goes_back_to_cosmos_after_a_blip(self):
        db = FakeDb()
        for c in db.values():
            c.fail = True
        set_store(MongoStore(lambda: db))
        with mock.patch.object(store_mod, "RETRY_PRIMARY_AFTER", 0):
            run(get_store().save_session(session(1)))  # Cosmos down: kept in memory for now
            for c in db.values():
                c.fail = False
            run(get_store().save_session(session(2)))  # Cosmos back: used again
        self.assertIn("cs_2", db["code_sessions"].docs)

    def test_indexes_go_through_novas_ensure_index(self):
        db = FakeDb()
        with mock.patch("nova.code.store.ensure_index", side_effect=lambda c, k, **o: c.create_index(k, **o)) as ens:
            run(MongoStore(lambda: db).list_turns("cs_1"))
        self.assertGreaterEqual(ens.call_count, 4)


if __name__ == "__main__":
    unittest.main()
