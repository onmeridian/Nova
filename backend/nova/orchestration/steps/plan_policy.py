"""Apply the same policy to new plans, fallback plans and approved continuations."""
import re

from nova.security.audit import emit_audit_event
from nova.security.guardrails import GuardrailEngine

_CREDENTIAL = re.compile(
    r"\b(?:pass[\s_-]*words?|passcodes?|credentials?|api[\s_-]*keys?|private[\s_-]*keys?|"
    r"(?:access|refresh|auth|session|bearer)[\s_-]*tokens?|client[\s_-]*secrets?|"
    r"one[\s_-]*time[\s_-]*(?:codes?|pins?)|otps?)\b"
)


def _unsafe(value, depth=0):
    if depth > 16:
        return True
    if isinstance(value, dict):
        return any(_unsafe(k, depth+1) or _unsafe(v, depth+1) for k, v in value.items())
    if isinstance(value, list):
        return any(_unsafe(x, depth+1) for x in value)
    if not isinstance(value, str):
        return False
    text = GuardrailEngine.detection_text(value).replace("_", " ")
    return bool(_CREDENTIAL.search(text) or
                GuardrailEngine.analyze_prompt_injection(text)["is_suspicious"])


def plan_denied(state, plan):
    from nova.orchestration.steps.utils import _available_tool_ids

    allowed = _available_tool_ids(state.get("blueprint") or {}) | {"none"}
    if isinstance(plan, list) and plan and all(
        isinstance(step, dict)
        and isinstance(step.get("tool"), str)
        and step["tool"] in allowed
        and isinstance(step.get("task"), str) and step["task"].strip()
        and isinstance(step.get("input", {}), dict)
        and not _unsafe(step)
        for step in plan
    ):
        return None

    emit_audit_event("flight_plan_blocked", trace_id=state.get("trace_id"))
    message = "Security policy blocked this plan. Check the requested tools and remove credential-related tasks."
    return {
        "direct_response": True, "is_approved": False, "structured_plan": [], "plan": "",
        "error": "TOOL_EXECUTION_REJECTED", "error_code": "flight_plan_blocked",
        "error_retryable": False, "validation_feedback": message, "final_response": message,
    }
