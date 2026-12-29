"""A person's own skills. Unlike sessions there is no memory fallback: a skill must not appear saved and be lost."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Callable

from nova.storage.indexes import ensure_index

COLLECTION = "nova_code_skills"
FIELDS = ("name", "description", "instructions", "enabled")


class MemorySkillStore:
    def __init__(self) -> None:
        self.records: dict[str, dict] = {}

    async def list(self, owner_id: str) -> list[dict]:
        mine = [copy.deepcopy(r) for r in self.records.values() if r["owner_id"] == owner_id]
        return sorted(mine, key=lambda r: r["name"])

    async def save(self, owner_id: str, skill_id: str, values: dict) -> None:
        self.records[skill_id] = {"id": skill_id, "owner_id": owner_id, "updated_at": datetime.now(timezone.utc),
                                  **{k: values[k] for k in FIELDS}}

    async def delete(self, owner_id: str, skill_id: str) -> None:
        if self.records.get(skill_id, {}).get("owner_id") == owner_id:
            del self.records[skill_id]


class MongoSkillStore:
    def __init__(self, get_db: Callable[[], Any]) -> None:
        self._get_db = get_db
        self._ready = False

    async def _collection(self, writing: bool = False):
        db = self._get_db()
        if db is None:
            raise RuntimeError("Nova started without a database")
        if writing and not self._ready:  # reading must not create anything
            await ensure_index(db[COLLECTION], [("owner_id", 1)])
            self._ready = True
        return db[COLLECTION]

    async def list(self, owner_id: str) -> list[dict]:
        docs = await (await self._collection()).find({"owner_id": owner_id}).to_list(200)
        for doc in docs:
            doc["id"] = doc.pop("_id")
        return sorted(docs, key=lambda r: r["name"])

    async def save(self, owner_id: str, skill_id: str, values: dict) -> None:
        doc = {"_id": skill_id, "owner_id": owner_id, "updated_at": datetime.now(timezone.utc),
               **{k: values[k] for k in FIELDS}}
        await (await self._collection(writing=True)).replace_one({"_id": skill_id, "owner_id": owner_id}, doc, upsert=True)

    async def delete(self, owner_id: str, skill_id: str) -> None:
        await (await self._collection()).delete_one({"_id": skill_id, "owner_id": owner_id})


_store = None


def get_skill_store():
    global _store
    if _store is None:
        from nova.storage.mongo import get_db
        _store = MongoSkillStore(get_db) if get_db() is not None else MemorySkillStore()
    return _store
