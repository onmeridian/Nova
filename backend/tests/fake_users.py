"""An in-memory users collection for the credential store and the connection tests."""

import copy
from types import SimpleNamespace

import bson

USER = str(bson.ObjectId())


class FakeUsers:
    def __init__(self, *ids):
        self.docs = {bson.ObjectId(i): {"_id": bson.ObjectId(i)} for i in (ids or (USER,))}

    async def find_one(self, flt, projection=None):
        doc = self.docs.get(flt["_id"])
        return copy.deepcopy(doc) if doc else None

    async def update_one(self, flt, update):
        doc = self.docs.get(flt["_id"])
        if doc is None:
            return SimpleNamespace(matched_count=0, modified_count=0)
        changed = 0
        for op, fields in update.items():
            for path, value in fields.items():
                *parents, leaf = path.split(".")
                node = doc
                for p in parents:
                    node = node.setdefault(p, {})
                if op == "$set":
                    node[leaf] = copy.deepcopy(value)
                    changed = 1
                elif op == "$unset" and leaf in node:
                    del node[leaf]
                    changed = 1
        return SimpleNamespace(matched_count=1, modified_count=changed)
