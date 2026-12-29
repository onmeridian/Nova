"""The coding agent's own permission check for connector tools."""

import asyncio
from datetime import datetime, timezone

import pytest

from nova.code.store import MemoryStore, SessionRecord
from nova.code.tool_policy import CodeToolPolicy, asks_first
from nova.tools.catalog.capability_catalog import CapabilityNotFound
from nova.tools.governance.agent_tool_policy import AgentToolNotAssigned
from nova.tools.schemas import (
    ExecutionContext, ExecutionTarget, ExecutionTargetKind, RiskLevel, ToolBuilderMetadata, ToolDefinitionSpec,
    ToolRef, VersionedCapabilityRef,
)

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


def spec(operation="list_issues", risk=RiskLevel.SENSITIVE_READ, approval=False, server_version="1.0.0",
         source="trusted_annotation"):
    return ToolDefinitionSpec(
        category="external_mcp", risk_level=risk, requires_approval=approval,
        input_schema={"type": "object", "properties": {}}, output_schema={"type": "object"},
        execution_target=ExecutionTarget(
            kind=ExecutionTargetKind.EXTERNAL_MCP, operation=operation,
            target_ref=VersionedCapabilityRef(capability_id="linear", version=server_version)),
        builder_metadata=ToolBuilderMetadata(operation_type="read", inference_source=source),
    )


class Catalog:
    def __init__(self, tool_owner="alice", allowed=("list_issues",), server_active=True, tool_server="1.0.0"):
        self.tool_owner, self.allowed, self.server_active, self.tool_server = tool_owner, allowed, server_active, tool_server

    async def list_owned_mcp_connections(self, user_id, limit=200):
        return [{"capability_id": "linear", "version": "1.0.1", "status": "active", "name": "Linear",
                 "spec": {"allowed_tool_names": list(self.allowed)}}]

    async def get_active_tool(self, ref, owner_user_id=None):
        if owner_user_id != self.tool_owner:
            raise CapabilityNotFound("not yours")
        return {"spec": spec(server_version=self.tool_server).model_dump(mode="json")}

    async def get(self, kind, capability_id, version, allowed_statuses=None):
        if not self.server_active:
            raise CapabilityNotFound("gone")
        return {}


def store(connectors=("linear",), owner="alice"):
    memory = MemoryStore()
    asyncio.run(memory.save_session(SessionRecord(id="s1", owner_id=owner, workspace="w", mode="act",
                                                  created_at=NOW, last_active=NOW, connectors=list(connectors))))
    return memory


def resolve(policy, user="alice"):
    context = ExecutionContext(user_id=user, tenant_id=user, agent_id="nova-code", role="user", trace_id="t",
                               thread_id="s1")
    return asyncio.run(policy.resolve(context, ToolRef(tool_id="linear.list_issues_x", version="1.0.0")))


def test_read_verb_does_not_ask():
    assert resolve(CodeToolPolicy(store(), Catalog())).confirmation_required is False


@pytest.mark.parametrize("policy_args", [
    {"store_args": {"owner": "bob"}},                       # another user's session
    {"catalog_args": {"tool_owner": "bob"}},                # another user's tool
    {"store_args": {"connectors": ()}},                     # connector switched off
    {"catalog_args": {"allowed": ("other",)}},              # name not allowed any more
    {"catalog_args": {"server_active": False}},             # old server version gone
])
def test_refuses(policy_args):
    policy = CodeToolPolicy(store(**policy_args.get("store_args", {})), Catalog(**policy_args.get("catalog_args", {})))
    with pytest.raises(AgentToolNotAssigned):
        resolve(policy)


@pytest.mark.parametrize("name", ["get_issue", "list-issues", "searchDocs", "find"])
def test_read_verbs(name):
    assert asks_first(spec(name), name) is False


@pytest.mark.parametrize("name", ["getaway", "close_invoice", "archive_customer", "findings_delete"])
def test_other_names_ask(name):
    assert asks_first(spec(name), name) is True


def test_stored_risk_still_asks_for_a_read_verb():
    assert asks_first(spec(risk=RiskLevel.WRITE), "get_and_update") is True
    assert asks_first(spec(approval=True), "get_issue") is True


def test_a_guessed_read_still_asks():
    assert asks_first(spec(source="generated"), "get_issue") is True


def test_broker_default_resolver_unchanged():
    import inspect
    from nova.tools.governance.execution_broker import ExecutionBroker
    for method in (ExecutionBroker.execute, ExecutionBroker.resume_approved):
        assert inspect.signature(method).parameters["resolve"].default is None
