from unittest import mock

from fastapi import HTTPException

from nova.api.routes import code
from nova.code.connectors import Connector
from nova.code.store import SessionRecord
from nova.settings import settings
from tests.test_code_agent_window import Base
from tests.test_code_connectors import tool

ALICE = {"_id": "alice"}


async def fake_available(user_id):
    return [Connector("linear", "1.0.0", "Linear", "linear", [tool("list_issues"), tool("create_issue")], ""),
            Connector("figma", "1.0.0", "Figma", "", [], "Reconnect it.")]


class ConnectorRouteTests(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        for owner, name, value in ((code, "get_store", lambda: self.store), (code, "hub", self.hub),
                                   (code, "_require_enabled", lambda: None),
                                   (code.connectors_mod, "available", fake_available),
                                   (settings, "ENABLE_GOVERNED_TOOL_RUNTIME", True)):
            patcher = mock.patch.object(owner, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.s = await self.session()
        record = await self.store.get_session(self.s.id, "alice")
        if record is None:
            await self.store.save_session(SessionRecord(id=self.s.id, owner_id="alice", workspace="w", mode="act",
                                                        created_at=self.s.created, last_active=self.s.created))

    async def put(self, ids, user=ALICE):
        return await code.set_session_connectors(self.s.id, code.ConnectorChoice(connectors=ids), user)

    async def status_of(self, call):
        with self.assertRaises(HTTPException) as refused:
            await call
        return refused.exception

    async def test_listing_gives_names_and_counts_only(self):
        out = await code.list_connectors(ALICE)
        self.assertEqual(out["enabled"], True)
        self.assertEqual(out["connectors"][0],
                         {"id": "linear", "name": "Linear", "icon": "linear", "tools": 2, "problem": ""})

    async def test_choosing_saves_once_each(self):
        self.assertEqual(await self.put(["linear", "linear"]), {"connectors": ["linear"]})
        self.assertEqual((await self.store.get_session(self.s.id, "alice")).connectors, ["linear"])

    async def test_refusals(self):
        self.assertEqual((await self.status_of(self.put(["linear"], {"_id": "bob"}))).status_code, 404)
        self.assertEqual((await self.status_of(self.put(["nope"]))).status_code, 422)
        with mock.patch.object(settings, "MCP_MAX_ACTIVE_TOOLS_PER_AGENT", 1):
            over = await self.status_of(self.put(["linear"]))
            self.assertIn("2 tools", over.detail)
        self.hub.try_lock_turn(self.s.id, "t")
        self.assertEqual((await self.status_of(self.put([]))).status_code, 409)

    async def test_off_on_this_server(self):
        with mock.patch.object(settings, "ENABLE_GOVERNED_TOOL_RUNTIME", False):
            self.assertEqual(await code.list_connectors(ALICE), {"enabled": False, "limit": 30, "connectors": []})
            self.assertEqual((await self.status_of(self.put(["linear"]))).status_code, 422)
            self.assertEqual(await self.put([]), {"connectors": []})
