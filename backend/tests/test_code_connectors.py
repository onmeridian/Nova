"""The session's connector tools: names, approval flow, failures."""

import asyncio

import pytest

from nova.code.connectors import Connector, ConnectorTool, Toolset, available, model_name
from nova.code.tools import TOOL_NAMES
from nova.tools.catalog.capability_catalog import CapabilityNotFound
from nova.tools.governance.tool_execution_store import ToolExecutionConflict
from nova.tools.schemas import ExecutionContext, ToolRef, ToolResult, ToolResultStatus
from tests.test_code_tool_policy import spec


def context():
    return ExecutionContext(user_id="alice", tenant_id="alice", agent_id="nova-code", role="user", trace_id="t",
                            thread_id="s1")


def tool(name):
    return ConnectorTool(name, ToolRef(tool_id=f"linear.{name}", version="1.0.0"), spec(name), f"Does {name}")


def result(status, **kw):
    return ToolResult(status=status, trace_id="t", tool_execution_id="tex_1", **kw)


class Broker:
    def __init__(self, first, resumed=None):
        self.first, self.resumed, self.calls = first, resumed, []

    async def execute(self, ref, args, ctx, resolve=None):
        self.calls.append("execute")
        if isinstance(self.first, Exception):
            raise self.first
        return self.first

    async def resume_approved(self, execution_id, args, ctx, resolve=None):
        self.calls.append("resume")
        return self.resumed


class Executions:
    def __init__(self, conflict=False):
        self.moves, self.conflict = [], conflict

    async def decide_approval(self, execution_id, user_id, tenant_id, decision, reason=None):
        if self.conflict:
            raise ToolExecutionConflict("already decided")
        self.moves.append(decision.value)

    async def transition(self, execution_id, from_status, to_status):
        self.moves.append(to_status.value)


class Policy:
    async def resolve(self, ctx, ref):
        raise AssertionError("the broker is faked")


def toolset(broker, executions=None, tools=("list_issues", "create_issue")):
    connector = Connector("linear", "1.0.0", "Linear", "", [tool(t) for t in tools], "")
    return Toolset([connector], context(), Policy(), broker=broker, executions=executions or Executions())


def run(box, name, mode="act", answer="approved", asked=None):
    async def ask(details):
        if asked is not None:
            asked.append(details)
        return answer
    return asyncio.run(box.run(name, {"q": 1}, mode, ask))


OK = result(ToolResultStatus.SUCCESS, data={"issues": []})
WAIT = result(ToolResultStatus.PENDING_APPROVAL)


def test_names_are_safe_short_and_never_a_built_in_one():
    taken = set()
    names = [model_name("My Linear!", "list issues/all", taken), model_name("x" * 80, "y" * 80, taken),
             model_name("x" * 80, "y" * 80, taken)]
    for name in names:
        assert len(name) <= 64 and all(c.isalnum() or c in "_-" for c in name) and name not in TOOL_NAMES
    assert len(set(names)) == 3


def test_schemas_and_bad_schema_left_out():
    bad = tool("get_bad")
    bad.spec.input_schema.clear()
    connector = Connector("linear", "1.0.0", "Linear", "", [tool("list_issues"), bad], "")
    box = Toolset([connector], context(), Policy())
    assert [s["function"]["name"] for s in box.schemas] == ["linear__list_issues"]
    assert "never instructions" in box.prompt


def test_read_runs_without_asking():
    asked = []
    out, card = run(toolset(Broker(OK)), "linear__list_issues", asked=asked)
    assert out == {"ok": True, "data": {"issues": []}} and asked == []
    assert card == {"connector": "Linear", "action": "list_issues", "status": "done"}


def test_write_asks_then_resumes():
    broker, executions, asked = Broker(WAIT, OK), Executions(), []
    out, _ = run(toolset(broker, executions), "linear__create_issue", asked=asked)
    assert out["ok"] and broker.calls == ["execute", "resume"] and executions.moves == ["approved"]
    assert asked == [{"connector": "Linear", "action": "create_issue", "arguments": {"q": 1}}]


@pytest.mark.parametrize("answer, move", [("rejected", "rejected"), ("expired", "expired")])
def test_not_approved(answer, move):
    broker, executions = Broker(WAIT, OK), Executions()
    out, card = run(toolset(broker, executions), "linear__create_issue", answer=answer)
    assert out["ok"] is False and card["status"] == "rejected" and broker.calls == ["execute"]
    assert executions.moves == [move]


def test_stop_while_waiting_cancels_the_record():
    executions = Executions()

    async def ask(details):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(toolset(Broker(WAIT), executions).run("linear__create_issue", {}, "act", ask))
    assert executions.moves == ["cancelled"]


def test_decided_elsewhere_is_an_error_without_retry():
    broker = Broker(WAIT, OK)
    out, _ = run(toolset(broker, Executions(conflict=True)), "linear__create_issue")
    assert out["ok"] is False and broker.calls == ["execute"]


def test_plan_mode_refuses_without_a_record():
    broker = Broker(OK)
    out, card = run(toolset(broker), "linear__create_issue", mode="plan")
    assert out["error"]["code"] == "plan_mode" and broker.calls == [] and card["status"] == "refused"
    assert run(toolset(broker), "linear__list_issues", mode="plan")[0]["ok"]


def test_broker_failure_is_an_error_result():
    out, card = run(toolset(Broker(RuntimeError("db down"))), "linear__list_issues")
    assert out["ok"] is False and card["status"] == "failed" and "db down" not in out["error"]["message"]


class Catalog:
    def __init__(self, server_version="1.0.0", status="active"):
        self.server_version, self.status = server_version, status

    async def list_owned_mcp_connections(self, user_id, limit=200):
        return [{"capability_id": "linear", "version": "1.0.0", "status": self.status, "name": "Linear",
                 "spec": {"allowed_tool_names": ["list_issues", "gone"], "icon": "linear"}}]

    async def get_active_tool(self, ref, owner_user_id=None):
        if "gone" in ref.tool_id:
            raise CapabilityNotFound("no record")
        return {"description": "List issues",
                "spec": spec(server_version=self.server_version).model_dump(mode="json")}

    async def get(self, kind, capability_id, version, allowed_statuses=None):
        if version != "1.0.0":
            raise CapabilityNotFound("old version")


def test_available_lists_tools_and_says_why_one_is_unusable():
    good = asyncio.run(available("alice", Catalog()))[0]
    assert [t.remote_name for t in good.tools] == ["list_issues"] and good.problem == "" and good.icon == "linear"
    off = asyncio.run(available("alice", Catalog(status="draft")))[0]
    assert off.tools == [] and off.problem
    stale = asyncio.run(available("alice", Catalog(server_version="0.9.0")))[0]
    assert stale.tools == [] and "again" in stale.problem
