"""Who may run a connector tool from the coding agent, and what asks first.

Custom agents keep `AgentToolPolicy`. Only server code hands this check to the Execution Broker.
"""

from __future__ import annotations

import re

from nova.tools.catalog.capability_catalog import CapabilityCatalog, CapabilityNotFound
from nova.tools.governance.agent_tool_policy import AgentToolNotAssigned
from nova.tools.governance.schemas import AgentToolGovernance
from nova.tools.schemas import (
    CapabilityKind, CapabilityStatus, ExecutionContext, RiskLevel, ToolDefinitionSpec, ToolRef,
)

_READ_VERB = re.compile(r"^(?:get|list|search|read|fetch|find)(?:$|[_\-]|(?=[A-Z]))")


def asks_first(spec: ToolDefinitionSpec, remote_name: str) -> bool:
    """Stricter than the stored risk level, which is guessed from words in the description."""
    return (spec.requires_approval or spec.risk_level in {RiskLevel.WRITE, RiskLevel.DESTRUCTIVE}
            or not _READ_VERB.match(remote_name))


async def current_connections(catalog, user_id: str) -> dict[str, dict]:
    """The person's usable connections by id: the newest active version of each."""
    found: dict[str, dict] = {}
    for record in await catalog.list_owned_mcp_connections(user_id):
        if record.get("status") == CapabilityStatus.ACTIVE.value:
            found.setdefault(record["capability_id"], record)  # newest first
    return found


class CodeToolPolicy:
    def __init__(self, store, catalog=CapabilityCatalog) -> None:
        self.store, self.catalog = store, catalog

    async def resolve(self, context: ExecutionContext, tool_ref: ToolRef) -> AgentToolGovernance:
        refused = AgentToolNotAssigned("Tool is not switched on for this coding session")
        session = await self.store.get_session(str(context.thread_id), context.user_id)
        if session is None:
            raise refused
        try:
            record = await self.catalog.get_active_tool(tool_ref, owner_user_id=context.user_id)
            spec = ToolDefinitionSpec.model_validate(record["spec"])
            server = spec.execution_target.target_ref
            if server is None or server.capability_id not in session.connectors:
                raise refused
            connection = (await current_connections(self.catalog, context.user_id)).get(server.capability_id)
            operation = spec.execution_target.operation
            if connection is None or operation not in (connection["spec"].get("allowed_tool_names") or []):
                raise refused
            await self.catalog.get(CapabilityKind.MCP_SERVER, server.capability_id, server.version,
                                   allowed_statuses={CapabilityStatus.ACTIVE})
        except CapabilityNotFound:
            raise refused from None
        return AgentToolGovernance(confirmation_required=asks_first(spec, operation))
