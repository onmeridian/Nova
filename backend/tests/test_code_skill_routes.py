import unittest
from unittest import mock

from fastapi import HTTPException

from nova.api.routes import code
from nova.code.skill_store import MemorySkillStore, MongoSkillStore

ALICE, BOB = {"_id": "alice"}, {"_id": "bob"}


def body(name="review-code", description="Review our way", instructions="Read the diff.", enabled=True):
    return code.SkillBody(name=name, description=description, instructions=instructions, enabled=enabled)


class SkillRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = MemorySkillStore()
        for name, value in (("get_skill_store", lambda: self.store), ("_require_enabled", lambda: None)):
            patcher = mock.patch.object(code, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def refused(self, call):
        with self.assertRaises(HTTPException) as error:
            await call
        return error.exception.status_code

    async def test_add_edit_list_delete(self):
        made = await code.create_skill(body(), ALICE)
        await code.update_skill(made["id"], body(description="New", enabled=False), ALICE)
        listed = (await code.list_skills(ALICE))["skills"]
        self.assertEqual([(s["name"], s["description"], s["enabled"]) for s in listed], [("review-code", "New", False)])
        await code.delete_skill(made["id"], ALICE)
        self.assertEqual((await code.list_skills(ALICE))["skills"], [])

    async def test_lists_the_library_alongside(self):
        found = (await code.list_skills(ALICE))["library"]
        self.assertEqual(len(found), 55)
        self.assertEqual(sorted(found[0]), ["description", "group", "name"])

    async def test_private_to_the_owner(self):
        made = await code.create_skill(body(), ALICE)
        self.assertEqual((await code.list_skills(BOB))["skills"], [])
        self.assertEqual(await self.refused(code.update_skill(made["id"], body(), BOB)), 404)
        self.assertEqual(await self.refused(code.delete_skill(made["id"], BOB)), 404)

    async def test_invalid_duplicate_and_limit(self):
        self.assertEqual(await self.refused(code.create_skill(body(name="Bad Name"), ALICE)), 422)
        await code.create_skill(body(), ALICE)
        self.assertEqual(await self.refused(code.create_skill(body(), ALICE)), 409)
        with mock.patch.object(code, "MAX_SKILLS", 1):
            self.assertEqual(await self.refused(code.create_skill(body(name="other"), ALICE)), 422)


class SkillStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_listing_creates_nothing(self):
        class Found:
            async def to_list(self, limit):
                return []

        class Collection:
            def find(self, query):
                return Found()  # any other call (create_index, replace_one) would fail the test

        self.assertEqual(await MongoSkillStore(lambda: {"nova_code_skills": Collection()}).list("alice"), [])
