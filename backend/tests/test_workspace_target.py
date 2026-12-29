"""WORKSPACE execution target: the broker hands calls to a pluggable driver dispatcher."""

import asyncio
import re
import unittest

from nova.tools.governance import workspace_target
from nova.tools.governance.workspace_target import dispatch_workspace, set_workspace_dispatcher
from nova.tools.schemas import (
    ExecutionContext,
    ExecutionTarget,
    ExecutionTargetKind,
    RiskLevel,
    ToolDefinitionSpec,
    ToolResult,
    ToolResultStatus,
    VersionedCapabilityRef,
)


def _context():
    return ExecutionContext(user_id="u", tenant_id="t", agent_id="coding", role="agent", trace_id="trace")


def _workspace_spec():
    return ToolDefinitionSpec(
        category="workspace", risk_level=RiskLevel.READ_ONLY,
        input_schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        output_schema={"type": "object"},
        execution_target=ExecutionTarget(
            kind=ExecutionTargetKind.WORKSPACE,
            target_ref=VersionedCapabilityRef(capability_id="nova_code_workspace", version="1.0.0"),
            operation="read_file",
        ),
    )


class WorkspaceTargetTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(set_workspace_dispatcher, None)

    def run_async(self, coro):
        return asyncio.run(coro)

    def test_enum_value(self):
        self.assertIs(ExecutionTargetKind("workspace"), ExecutionTargetKind.WORKSPACE)

    def test_no_dispatcher_returns_clean_error(self):
        set_workspace_dispatcher(None)
        result = self.run_async(dispatch_workspace(
            "read_file", {"path": "a.py"}, context=_context(), trace_id="trace", execution_id="tex-1", timeout_seconds=30,
        ))
        self.assertEqual(result.status, ToolResultStatus.ERROR)
        self.assertEqual(result.error.code, "workspace_driver_unavailable")
        self.assertEqual(result.error.message, "No workspace driver is connected for this session.")
        self.assertTrue(result.error.retryable)
        self.assertEqual((result.trace_id, result.tool_execution_id), ("trace", "tex-1"))

    def test_registered_dispatcher_receives_call(self):
        calls = []

        async def fake(operation, arguments, context, trace_id, execution_id, timeout_seconds):
            calls.append((operation, arguments, context.agent_id, trace_id, execution_id, timeout_seconds))
            return ToolResult(status=ToolResultStatus.SUCCESS, data={"text": "hi"}, trace_id=trace_id)

        set_workspace_dispatcher(fake)
        result = self.run_async(dispatch_workspace(
            "read_file", {"path": "a.py"}, context=_context(), trace_id="trace", execution_id="tex-2", timeout_seconds=12,
        ))
        self.assertEqual(result.status, ToolResultStatus.SUCCESS)
        self.assertEqual(calls, [("read_file", {"path": "a.py"}, "coding", "trace", "tex-2", 12)])

    def test_dispatcher_exception_becomes_error_result(self):
        async def broken(*_args):
            raise RuntimeError("socket dropped")

        set_workspace_dispatcher(broken)
        result = self.run_async(dispatch_workspace(
            "read_file", {}, context=_context(), trace_id="trace", execution_id="tex-3", timeout_seconds=5,
        ))
        self.assertEqual(result.status, ToolResultStatus.ERROR)
        self.assertEqual(result.error.code, "workspace_driver_failed")
        self.assertNotIn("socket dropped", result.error.message)  # internals stay out of model context

    def test_broker_routes_workspace_kind(self):
        from nova.tools.governance.execution_broker import ExecutionBroker

        seen = []

        async def fake(operation, arguments, context, trace_id, execution_id, timeout_seconds):
            seen.append(operation)
            return ToolResult(status=ToolResultStatus.SUCCESS, trace_id=trace_id)

        set_workspace_dispatcher(fake)
        spec = _workspace_spec()
        result = self.run_async(ExecutionBroker._dispatch(
            spec, {"path": "a.py"}, trace_id="trace", execution_id="tex-4", context=_context(),
        ))
        self.assertEqual(result.status, ToolResultStatus.SUCCESS)
        self.assertEqual(seen, ["read_file"])

    def test_module_has_no_nova_code_import(self):
        # Layering: tools must not depend on nova.code; nova.code registers itself here.
        source = open(workspace_target.__file__, encoding="utf-8").read()
        self.assertIsNone(re.search(r"^\s*(from|import)\s+nova\.code\b", source, re.MULTILINE))


if __name__ == "__main__":
    unittest.main()
