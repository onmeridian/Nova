"""Connectors through a whole turn: switched on, approved, stopped, and Auto mode afterwards."""

from datetime import datetime, timezone
from unittest.mock import patch

from nova.code.connectors import Connector, Toolset
from nova.code.runtime import SessionRuntime
from nova.code.store import SessionRecord
from nova.settings import settings
from nova.tools.schemas import ToolResultStatus
from tests.test_code_connectors import Broker, Executions, result, tool
from tests.test_code_runtime import DriverHarness, tool_call

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


async def one_connector(owner):
    return [Connector("linear", "1.0.0", "Linear", "", [tool("list_issues"), tool("create_issue")], "")]


async def identity(owner):
    return owner, "user"


class ConnectorRuntimeTests(DriverHarness):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        flag = patch.object(settings, "ENABLE_GOVERNED_TOOL_RUNTIME", True)
        flag.start()
        self.addCleanup(flag.stop)
        await self.store.save_session(SessionRecord(id=self.sid, owner_id="alice", workspace="demo", mode="act",
                                                    created_at=NOW, last_active=NOW, connectors=["linear"]))
        self.broker = Broker(result(ToolResultStatus.SUCCESS, data={"issues": []}))
        self.executions = Executions()
        self.wire(self.rt, one_connector)

    def wire(self, rt, connectors):
        rt.connectors, rt.identity = connectors, identity
        rt.connector_tools = lambda chosen, context, policy, limit: Toolset(
            chosen, context, policy, broker=self.broker, executions=self.executions, limit=limit)

    def call(self, name, id):
        return ("", [tool_call(name, {}, id=id)])

    def approvals(self):
        return [e.payload["kind"] for e in self.of("approval.request")]

    async def test_a_write_shows_a_connector_card_and_resumes(self):
        self.broker = Broker(result(ToolResultStatus.PENDING_APPROVAL), result(ToolResultStatus.SUCCESS, data={}))
        await self.turn("make one", self.call("linear__create_issue", "l1"))
        card = self.of("approval.request")[0].payload
        self.assertEqual((card["kind"], card["connector"], card["action"]), ("connector", "Linear", "create_issue"))
        self.assertEqual(self.broker.calls, ["execute", "resume"])

    async def test_nothing_is_offered_when_switched_off(self):
        await self.store.set_connectors(self.sid, "alice", [])
        await self.turn("list", self.call("linear__list_issues", "l1"))
        self.assertEqual(self.broker.calls, [])

    async def test_nothing_is_offered_when_the_setting_is_off(self):
        with patch.object(settings, "ENABLE_GOVERNED_TOOL_RUNTIME", False):
            await self.turn("list", self.call("linear__list_issues", "l1"))
        self.assertEqual(self.broker.calls, [])

    async def test_auto_mode_stays_careful_in_later_turns_and_after_a_restart(self):
        await self.turn("list", self.call("linear__list_issues", "l1"))
        self.assertTrue((await self.store.get_session(self.sid, "alice")).outside_content)
        self.rt = SessionRuntime(self.hub, llm=self.llm, store=self.store)
        self.wire(self.rt, one_connector)
        self.llm.script.extend([("", [tool_call("run_command", {"command": "echo hi"}, id="r1")])])
        before = len(self.of("turn.stored"))
        self.send("user.message", text="run", auto_run=True)
        await self.until(lambda: len(self.of("turn.stored")) > before)
        self.assertEqual(self.approvals(), ["command"])

    async def test_a_broken_catalog_still_answers(self):
        async def broken(owner):
            raise RuntimeError("catalog down")
        self.wire(self.rt, broken)
        stored = await self.turn("hello")
        self.assertEqual(stored["stop_reason"], "completed")
        self.assertIn("connectors_unavailable", [e.payload.get("code") for e in self.of("error")])

    async def test_stop_while_a_card_waits_cancels_the_record(self):
        self.broker = Broker(result(ToolResultStatus.PENDING_APPROVAL))
        self.hub.subscribe(self.sid, "ui", lambda e: None)
        self.on_ui = self.ui.append
        self.rt._control_original = self.rt._control
        self.rt._control = lambda sid, env, role: (None if env.type.value == "approval.decision"
                                                   else self.rt._control_original(sid, env, role))
        self.llm.script.append(self.call("linear__create_issue", "l1"))
        self.send("user.message", text="make one")
        await self.until(lambda: self.of("approval.request"))
        self.send("run.cancel")
        await self.until(lambda: self.of("turn.stored"))
        self.assertEqual(self.executions.moves, ["cancelled"])
