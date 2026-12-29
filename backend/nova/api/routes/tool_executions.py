"""Owned tool-execution audit and approval endpoints."""

import re

from fastapi import APIRouter, Depends, HTTPException

from nova.tools.governance.tool_execution_store import (
    ToolExecutionConflict,
    ToolExecutionNotFound,
    ToolExecutionStore,
    ToolExecutionStoreError,
)
from nova.agents.runtime.service import _build_collaboration_payload
from nova.auth.dependencies import get_current_user
from nova.tools.schemas import ApprovalDecisionRequest
from nova.tools.schemas import ExecutionContext, ToolExecutionStatus, ToolResultStatus
from nova.tools.governance.execution_broker import ExecutionBroker
from nova.orchestration.graph import AgentExecutor
from nova.storage.runtime_store import AgentRuntimeStore
from nova.storage.mongo import get_db
from bson import ObjectId
from datetime import datetime, timezone


router = APIRouter(prefix="/api/tool-executions", tags=["Tool Executions"])


def _identity(user: dict) -> tuple[str, str]:
    user_id = str(user.get("_id") or "")
    tenant_id = str(user.get("tenant_id") or user_id)
    return user_id, tenant_id


def _safe(document: dict) -> dict:
    result = dict(document)
    result.pop("_id", None)
    result.pop("input_hash", None)
    result.pop("scopes", None)
    result.pop("payload_ciphertext", None)
    result.pop("continuation_ciphertext", None)
    return result


_SECRET_NAME = re.compile(
    r"pass(word|wd|phrase|code)|secret|token|credential|authorization|cookie|(api|private|access|account)[_-]?key|\bpin\b|\bcvv\b",
    re.IGNORECASE,
)
_MAX_SHOWN = 4000


def _shown(value, name: str = ""):
    """A value as the approver may see it: secrets hidden, very long text shortened."""
    if name and _SECRET_NAME.search(name):
        return "(hidden)"
    if isinstance(value, dict):
        return {str(key): _shown(item, str(key)) for key, item in value.items()}
    if isinstance(value, list):
        shown = [_shown(item) for item in value[:50]]
        return shown + [f"… and {len(value) - 50} more"] if len(value) > 50 else shown
    if isinstance(value, str) and len(value) > _MAX_SHOWN:
        return f"{value[:_MAX_SHOWN]}… ({len(value) - _MAX_SHOWN} more characters)"
    return value


def _with_values(document: dict) -> dict:
    """The execution plus what it will do, while someone still has to decide."""
    result = _safe(document)
    ciphertext = document.get("payload_ciphertext")
    if ciphertext and document.get("status") == ToolExecutionStatus.PENDING_APPROVAL.value:
        try:
            result["input_values"] = _shown(ToolExecutionStore.decrypt_arguments(ciphertext))
        except ValueError:
            result["input_values"] = None  # the card says that the values cannot be shown
    return result


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, ToolExecutionNotFound):
        return HTTPException(status_code=404, detail="Tool execution was not found")
    if isinstance(exc, ToolExecutionConflict):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=503, detail="Tool execution store is unavailable")


@router.get("/{execution_id}")
async def get_tool_execution(
    execution_id: str,
    current_user: dict = Depends(get_current_user),
):
    user_id, tenant_id = _identity(current_user)
    try:
        return _with_values(await ToolExecutionStore.get_owned(execution_id, user_id, tenant_id))
    except (ToolExecutionNotFound, ToolExecutionStoreError) as exc:
        raise _error(exc) from exc


@router.post("/{execution_id}/approval")
async def decide_tool_execution(
    execution_id: str,
    body: ApprovalDecisionRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id, tenant_id = _identity(current_user)
    try:
        document = await ToolExecutionStore.decide_approval(
            execution_id,
            user_id=user_id,
            tenant_id=tenant_id,
            decision=body.decision,
            reason=body.reason,
        )
        return _safe(document)
    except (ToolExecutionNotFound, ToolExecutionConflict, ToolExecutionStoreError) as exc:
        raise _error(exc) from exc


@router.post("/{execution_id}/resume")
async def resume_tool_execution(
    execution_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Resume an owned approved execution using its encrypted original payload."""
    user_id, tenant_id = _identity(current_user)
    try:
        execution = await ToolExecutionStore.get_owned(execution_id, user_id, tenant_id)
        continuation = ToolExecutionStore.decrypt_continuation(execution)
        context = ExecutionContext(
            user_id=user_id,
            tenant_id=tenant_id,
            agent_id=execution["agent_id"],
            role=execution["role"],
            trace_id=execution["trace_id"],
            agent_run_id=execution.get("agent_run_id"),
            thread_id=execution.get("thread_id"),
            file_ids=execution.get("file_ids") or [],
            scopes=execution.get("scopes") or [],
        )
        tool_result = await ExecutionBroker.resume_approved(
            execution_id, None, context
        )
        if not continuation:
            return tool_result

        # Continue the original custom-agent run from its encrypted checkpoint.
        # The provider result is injected as data; the LLM never chooses a new
        # tool identifier during this hand-off.
        agent_id = execution["agent_id"]
        from nova.agents.service import get_accessible_agent
        agent = await get_accessible_agent(agent_id, user_id, include_inactive_owner=True)
        pending_step = continuation.get("pending_step") or {}
        blackboard = dict(continuation.get("blackboard") or {})
        blackboard.pop("pending_tool_execution_id", None)
        output_key = pending_step.get("output_key") or f"step_{pending_step.get('step', 1)}"
        blackboard[output_key] = tool_result.data
        failed = tool_result.status != ToolResultStatus.SUCCESS
        remaining = (continuation.get("plan") or [])[int(continuation.get("next_step_index") or 0):]
        if failed:
            # The later steps depend on this one, so the run stops here.
            reason = tool_result.error.message if tool_result.error else tool_result.metadata.get("reason")
            resumed = {"status": "error", "message": f"The approved action failed: {reason or 'no reason was given'}"}
        elif remaining:
            resumed = await AgentExecutor.run_async(
                blueprint=agent,
                query=continuation.get("query") or "Continue the approved task",
                trace_id=execution.get("trace_id"),
                pii_map=continuation.get("pii_map") or {},
                pre_approved_plan=remaining,
                blackboard=blackboard,
                user_id=user_id,
                tenant_id=tenant_id,
                agent_id=agent_id,
                thread_id=execution.get("thread_id") or "",
                file_ids=execution.get("file_ids") or [],
                agent_run_id=execution.get("agent_run_id") or "",
            )
            resumed.pop("pii_map", None)
        else:
            resumed = {"status": "success", "message": str(tool_result.data or "Tool completed")}

        run_id = execution.get("agent_run_id")
        if run_id:
            try:
                run_filter = {"_id": ObjectId(run_id), "user_id": user_id}
            except Exception:
                run_filter = {"_id": run_id, "user_id": user_id}
            status = "pending_approval" if resumed.get("hitl_pending") else ("success" if resumed.get("status") != "error" else "error")
            await get_db()["agent_runs"].update_one(
                run_filter,
                {"$set": {"status": status, "updated_at": datetime.now(timezone.utc),
                          "completed_at": None if status == "pending_approval" else datetime.now(timezone.utc),
                          "tool_execution_id": resumed.get("tool_execution_id")}},
            )
        await ToolExecutionStore.clear_continuation(execution_id, user_id=user_id)
        return {
            "status": "success" if resumed.get("status") != "error" else "error",
            "response": resumed.get("message") or resumed.get("response") or "Tool completed",
            "tool_execution_id": execution_id,
            "agent_run_id": run_id,
            "thread_id": execution.get("thread_id"),
            "data": resumed,
            "approved_role": pending_step.get("role") or execution["role"],
            "collaboration": _build_collaboration_payload(resumed) if resumed.get("step_outputs") else None,
        }
    except (ToolExecutionNotFound, ToolExecutionConflict, ToolExecutionStoreError) as exc:
        raise _error(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
