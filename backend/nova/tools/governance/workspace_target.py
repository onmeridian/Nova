"""WORKSPACE execution target: governed tool calls that run on a Nova Code driver.

The broker dispatches WORKSPACE tools here after policy, approval and audit.
Tools sit below nova.code in the layering, so nova.code registers its driver
bridge with set_workspace_dispatcher() instead of being imported from here.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable, Optional

from nova.tools.schemas import ExecutionContext, ToolError, ToolResult, ToolResultStatus

logger = logging.getLogger(__name__)

# (operation, arguments, context, trace_id, execution_id, timeout_seconds) -> ToolResult
WorkspaceDispatcher = Callable[[str, dict, ExecutionContext, str, str, int], Awaitable[ToolResult]]

_dispatcher: Optional[WorkspaceDispatcher] = None


def set_workspace_dispatcher(fn: Optional[WorkspaceDispatcher]) -> None:
    global _dispatcher
    _dispatcher = fn


def _error(trace_id: str, execution_id: str, code: str, message: str) -> ToolResult:
    return ToolResult(
        status=ToolResultStatus.ERROR,
        trace_id=trace_id,
        tool_execution_id=execution_id,
        error=ToolError(code=code, message=message, retryable=True),
    )


async def dispatch_workspace(
    operation: str,
    arguments: dict[str, Any],
    *,
    context: ExecutionContext,
    trace_id: str,
    execution_id: str,
    timeout_seconds: int,
) -> ToolResult:
    if _dispatcher is None:
        return _error(trace_id, execution_id, "workspace_driver_unavailable",
                      "No workspace driver is connected for this session.")
    try:
        return await _dispatcher(operation, arguments, context, trace_id, execution_id, timeout_seconds)
    except Exception:
        logger.exception("Workspace driver call failed: %s", operation)
        return _error(trace_id, execution_id, "workspace_driver_failed",
                      "The workspace driver could not complete this call.")
