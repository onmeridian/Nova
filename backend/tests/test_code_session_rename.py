"""Renaming and removing a session from the list."""

from unittest import mock

from fastapi import HTTPException

from nova.api.routes import code
from tests.test_code_agent_window import Base, turn


class RenameRemoveTests(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        for target, value in (("get_store", lambda: self.store), ("hub", self.hub), ("_require_enabled", lambda: None)):
            patcher = mock.patch.object(code, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def test_a_new_name_sticks_and_later_messages_do_not_replace_it(self):
        s = await self.session()
        await code.rename_session(s.id, code.RenameRequest(title="  Calculator\n app "), {"_id": "alice"})
        await self.store.save_turn(turn(s.id, 0, "something else"))
        self.assertEqual((await self.store.get_session(s.id, "alice")).title, "Calculator app")

    async def test_removing_deletes_the_session_and_its_messages(self):
        s = await self.session()
        await self.store.save_turn(turn(s.id, 0, "hello"))
        await code.delete_session(s.id, {"_id": "alice"})
        self.assertIsNone(await self.store.get_session(s.id, "alice"))
        self.assertEqual(await self.store.list_turns(s.id), [])
        self.assertIsNone(self.hub.get(s.id, "alice"))

    async def test_someone_else_can_do_neither(self):
        s = await self.session()
        for call in (code.rename_session(s.id, code.RenameRequest(title="x"), {"_id": "bob"}),
                     code.delete_session(s.id, {"_id": "bob"})):
            with self.assertRaises(HTTPException) as refused:
                await call
            self.assertEqual(refused.exception.status_code, 404)
        self.assertIsNotNone(await self.store.get_session(s.id, "alice"))

    async def test_a_working_agent_is_not_removed(self):
        s = await self.session()
        self.hub.try_lock_turn(s.id, "t")
        with self.assertRaises(HTTPException) as refused:
            await code.delete_session(s.id, {"_id": "alice"})
        self.assertEqual(refused.exception.status_code, 409)
