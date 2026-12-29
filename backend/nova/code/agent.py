"""The coding agent's loop for one user turn.

Everything outside the loop is passed in, so the loop can be tested with fakes:
  llm(messages, tools, on_text=callback) -> {content, tool_calls, total_tokens}
    (on_text gets reply text pieces as they stream; a model that doesn't stream may ignore it)
  call_tool(op, args) -> {"ok": True, "data": {...}} | {"ok": False, "error": {"code", "message"}}
  ask_approval(kind, details) -> bool
  emit(message_type, payload)
`history` holds the conversation (without the system prompt) and is extended in place.
"""

from __future__ import annotations

import asyncio
import re
import difflib
import json
import uuid
import secrets
import time
from typing import Any, Awaitable, Callable

from nova.code.eol import eol, to_crlf
from nova.code import skills as skills_mod
from nova.code.tools import NO_APPROVAL_TOOLS, READ_ONLY_TOOLS, TOOL_NAMES, TOOL_OPS, TOOL_SCHEMAS, system_prompt

MAX_MODEL_CALLS = 12
MAX_TOOL_CALLS = 40
TOKEN_BUDGET = 200_000
REPEATED_FAILURES = 3  # the same failing call this many times in a row ends the turn
MAX_TOOL_RESULT_CHARS = 20_000
MAX_DIFF_CHARS = 60_000

LLM = Callable[..., Awaitable[dict]]  # (messages, tools, on_text=callback)
DELTA_MAX_CHARS = 200
DELTA_MAX_WAIT = 0.05
CallTool = Callable[..., Awaitable[dict]]  # (op, args, call_id=None)
AskApproval = Callable[[str, dict], Awaitable[bool]]
Emit = Callable[[str, dict], None]
BeforeWrite = Callable[[str], Awaitable["dict | None"]]  # path -> None to go ahead, or an error result
AfterWrite = Callable[[str, str], Awaitable[None]]  # path, sha256 of what was written
WRITE_TOOLS = ("write_file", "edit_file")
MAX_TODOS, MAX_TODO_CHARS = 20, 200
TODO_STATUS = ("pending", "in_progress", "done")


def _for_model(result: dict) -> str:
    text = json.dumps(result, ensure_ascii=False)
    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[:MAX_TOOL_RESULT_CHARS] + " …[truncated: read a smaller range or narrow the search]"
    return text


def _error(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def _diff(path: str, before: str, after: str) -> str:
    lines = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                 fromfile=f"a/{path}", tofile=f"b/{path}")
    text = "".join(lines)
    return text if len(text) <= MAX_DIFF_CHARS else text[:MAX_DIFF_CHARS] + "\n…(diff cut)…\n"


MAX_INLINE_DIFF_BYTES = 65_536  # before + after ride along only when small (replay buffer)


def _edit_info(path: str, before: str, after: str, new_file: bool) -> dict:
    info: dict[str, Any] = {"path": path, "diff": _diff(path, before, after), "new_file": new_file}
    if len(before.encode("utf-8")) + len(after.encode("utf-8")) <= MAX_INLINE_DIFF_BYTES:
        info.update(before=before, after=after)
    return info


PUSH_REFUSED = "Pushing is the user's job: ask them to press Push."
GIT_PUSH = re.compile(r"\bgit\b(?:\s+-\S+(?:\s+\S+)?)*\s+push\b")


async def _approval_details(name: str, args: dict, call_tool: CallTool) -> tuple[str, dict, str | None] | dict:
    """What to show the user plus the hash the write must still find, or an error result."""
    if name == "run_command":
        return "command", {"command": args["command"]}, None
    if name == "git_commit":
        paths = args.get("paths")
        if isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths):
            return "commit", {"message": args["message"], "files": paths}, None
        status = await call_tool("git.status", {})
        if not status.get("ok"):
            return status
        files = [e["path"] for e in (status.get("data") or {}).get("entries", []) if e.get("staged")]
        if not files:
            return _error("nothing_staged", "Nothing is staged to commit. Pass the paths to commit.")
        return "commit", {"message": args["message"], "files": files}, None
    path = args["path"]
    current = await call_tool("read_file", {"path": path})
    if not current.get("ok"):
        if name == "write_file" and (current.get("error") or {}).get("code") == "not_found":
            return "edit", _edit_info(path, "", args["content"], True), ""  # "" = must still not exist
        return current
    data = current.get("data") or {}
    if data.get("binary") or data.get("utf8") is False:
        return _error("not_text", f"{path} isn't UTF-8 text, so it can't be changed safely.")
    before, expected = data.get("content", ""), data.get("sha256")
    crlf = eol(before) == "crlf"  # the driver writes CRLF into CRLF files; show the same here
    if name == "write_file":
        content = args["content"]
        if crlf and "\r" not in content:
            content = to_crlf(content)
        return "edit", _edit_info(path, before, content, False), expected
    old_text, new_text = (to_crlf(args["old_text"]), to_crlf(args["new_text"])) if crlf else (args["old_text"], args["new_text"])
    count = before.count(old_text)
    if count != 1:
        return _error("no_match" if count == 0 else "ambiguous_match",
                      f"old_text occurs {count} times in {path}; it must occur exactly once.")
    after = before.replace(old_text, new_text, 1)
    return "edit", _edit_info(path, before, after, False), expected


def _cut_off(call: dict, emit: Emit) -> dict:
    """A call the output limit stopped half-way: nothing runs, and "try again" would only repeat it."""
    result = _error("reply_cut_off", "The reply hit its length limit before this call was finished, so nothing "
                                     "was changed. Do it in smaller pieces: write a shorter file first, then "
                                     "add to it with edit_file.")
    emit("agent.step", {"call_id": call["id"], "tool": call["name"], "args": {}, "status": "failed",
                        "error": result["error"]})
    return result


def _todo(args: dict | None, emit: Emit) -> dict:
    """The to-do list is only shown to the user: no card, no approval, allowed in plan mode."""
    items = (args or {}).get("items")
    valid = isinstance(items, list) and len(items) <= MAX_TODOS and all(
        isinstance(i, dict) and isinstance(i.get("text"), str) and 0 < len(i["text"].strip()) <= MAX_TODO_CHARS
        and i.get("status") in TODO_STATUS for i in items)
    if not valid:
        return _error("bad_arguments", f"items: up to {MAX_TODOS} of {{text (1-{MAX_TODO_CHARS} characters), "
                                       f"status: {', '.join(TODO_STATUS)}}}.")
    emit("agent.todo", {"items": [{"text": i["text"].strip(), "status": i["status"]} for i in items]})
    return {"ok": True, "data": {"shown": len(items)}}


async def _run_tool(call: dict, mode: str, call_tool: CallTool, ask_approval: AskApproval, emit: Emit,
                    before_write: BeforeWrite | None = None, after_write: AfterWrite | None = None,
                    auto_accept: bool = False, auto_run: bool = False, toolset=None, outside=None,
                    skills: list | None = None) -> dict:
    name, args, call_id = call["name"], call["arguments"], call["id"]

    def finish(status: str, result: dict) -> dict:
        payload: dict[str, Any] = {"call_id": call_id, "tool": name, "args": args or {}, "status": status}
        if not result.get("ok", True):
            payload["error"] = result.get("error")
        if name == "run_command" and result.get("ok"):
            data = result.get("data") or {}
            payload.update({key: data.get(key) for key in ("exit_code", "timed_out", "killed")})
        emit("agent.step", payload)
        return result

    if name == "todo_write":
        return _todo(args, emit)

    if skills and name == "use_skill":
        return _use_skill(call, skills, emit)

    if toolset is not None and name in toolset.names:
        return await _run_connector(call, mode, toolset, ask_approval, emit)

    tool_args = args
    applied: dict = {}  # the diff of an edit applied without asking
    if name not in TOOL_NAMES:
        return finish("failed", _error("unknown_tool", f"There is no tool called {name}."))
    if args is None:
        return finish("failed", _error("bad_arguments", "The tool arguments were not valid JSON; try again."))
    if name in NO_APPROVAL_TOOLS and mode == "plan":
        return finish("refused", _error("plan_mode", "Plan mode is on: changes and commands are not allowed. "
                                                     "Describe the change in your plan instead."))
    if name not in READ_ONLY_TOOLS and name not in NO_APPROVAL_TOOLS:
        if mode == "plan":
            return finish("refused", _error("plan_mode", "Plan mode is on: changes and commands are not allowed. "
                                                         "Describe the change in your plan instead."))
        required = {"run_command": ["command"], "write_file": ["path", "content"],
                    "edit_file": ["path", "old_text", "new_text"], "git_commit": ["message"]}[name]
        if any(not isinstance(args.get(key), str) for key in required):
            return finish("failed", _error("bad_arguments", f"{name} needs {', '.join(required)}."))
        if name == "run_command" and GIT_PUSH.search(args["command"]):
            return finish("refused", _error("push_refused", PUSH_REFUSED))
        details = await _approval_details(name, args, call_tool)
        if isinstance(details, dict):
            return finish("failed", details)
        kind, info, expected = details
        if kind == "edit" and auto_accept:
            applied = {"diff": info["diff"], "new_file": info["new_file"], "auto": True}
        # Auto mode: the person chose not to be asked. Not once outside text has reached the conversation.
        elif kind == "command" and auto_run and not (outside is not None and outside()):
            applied = {"auto": True}
        elif not await ask_approval(kind, info):
            return finish("rejected", _error("rejected", "The user rejected this. Don't repeat it."))
        if expected is not None:  # the write fails instead of clobbering a file that changed since the diff
            tool_args = {**args, "expected_sha256": expected}
        if name in WRITE_TOOLS and before_write is not None:  # e.g. keep an undo copy first
            refusal = await before_write(args["path"])
            if refusal is not None:
                return finish("failed", refusal)
    # The card starts only once the tool really runs (after any approval), and the
    # driver tags streamed output with this same id so it lands on the card.
    emit("agent.step", {"call_id": call_id, "tool": name, "args": args, "status": "running", **applied})
    result = await call_tool(TOOL_OPS.get(name, name), tool_args, call_id=call_id)
    data = result.get("data") or {}
    if name in WRITE_TOOLS and result.get("ok") and after_write is not None:
        await after_write(args["path"], str(data.get("sha256", "")))
    ended_badly = name == "run_command" and (data.get("exit_code") or data.get("timed_out") or data.get("killed"))
    return finish("done" if result.get("ok") and not ended_badly else "failed", result)


async def _run_connector(call: dict, mode: str, toolset, ask_approval: AskApproval, emit: Emit) -> dict:
    name, args, call_id = call["name"], call["arguments"], call["id"]
    base = {"call_id": call_id, "tool": name, "args": args or {}, **toolset.labels(name)}
    if args is None:
        result = _error("bad_arguments", "The tool arguments were not valid JSON; try again.")
        emit("agent.step", {**base, "status": "failed", "error": result["error"]})
        return result

    async def ask(details: dict) -> str:
        return await ask_approval("connector", details)

    emit("agent.step", {**base, "status": "running"})
    result, card = await toolset.run(name, args, mode, ask)
    emit("agent.step", {**base, **card, **({} if result.get("ok") else {"error": result.get("error")})})
    return result


def _use_skill(call: dict, skills: list, emit: Emit) -> dict:
    """Reading instructions changes nothing: no approval, allowed in plan mode."""
    args = call["arguments"] or {}
    skill = next((s for s in skills if s.name == args.get("name")), None)
    result = ({"ok": True, "data": {"name": skill.name, "instructions": skill.body}} if skill else
              _error("unknown_skill", f"There is no skill called that. Available: "
                                      f"{', '.join(sorted(s.name for s in skills))}."))
    emit("agent.step", {"call_id": call["id"], "tool": "use_skill", "args": args,
                        "status": "done" if skill else "failed", **({} if skill else {"error": result["error"]})})
    return result


class _DeltaBatcher:
    """Collects streamed text and sends it as agent.delta at most every 50 ms or 200 characters."""

    def __init__(self, emit: Emit) -> None:
        self.emit = emit
        self.message_id = "m_" + secrets.token_hex(6)
        self.buffer: list[str] = []
        self.size = 0
        self.sent_any = False
        self.last = time.monotonic()
        self.timer: asyncio.TimerHandle | None = None

    def add(self, piece: str) -> None:
        if not piece:
            return
        self.buffer.append(piece)
        self.size += len(piece)
        if self.size >= DELTA_MAX_CHARS or time.monotonic() - self.last >= DELTA_MAX_WAIT:
            self.flush()
        elif self.timer is None:
            try:
                self.timer = asyncio.get_running_loop().call_later(DELTA_MAX_WAIT, self.flush)
            except RuntimeError:  # no loop: the next piece or the end flushes
                pass

    def flush(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        if self.buffer:
            self.emit("agent.delta", {"text": "".join(self.buffer), "message_id": self.message_id})
            self.buffer, self.size, self.sent_any = [], 0, True
        self.last = time.monotonic()

    def finish(self, content: str) -> None:
        self.flush()
        if content and not self.sent_any:  # the model answered without streaming
            self.emit("agent.delta", {"text": content, "message_id": self.message_id})


async def run_turn(
    *,
    history: list[dict],
    user_text: str | list,  # a list when the message carries images
    mode: str,
    workspace: str,
    llm: LLM,
    call_tool: CallTool,
    ask_approval: AskApproval,
    emit: Emit,
    max_model_calls: int = MAX_MODEL_CALLS,
    max_tool_calls: int = MAX_TOOL_CALLS,
    token_budget: int = TOKEN_BUDGET,
    check_budget: Callable[[], str | None] | None = None,
    before_write: BeforeWrite | None = None,
    after_write: AfterWrite | None = None,
    scratchbook: str = "",
    instructions: str = "",
    auto_accept: bool = False,
    auto_run: bool = False,
    toolset=None,  # the session's connector tools (nova.code.connectors.Toolset)
    outside: Callable[[], bool] | None = None,  # true once a connector has answered in this session
    skills: list | None = None,  # nova.code.skills.Skill on offer this turn
    run_skill=None,  # the one the person ran with /name
) -> str:
    """Run until the model answers without tools. Returns the stop reason: completed, max_model_calls,
    max_tool_calls, turn_tokens, repeated_failure, or whatever check_budget returned."""
    history.append({"role": "user", "content": user_text})
    if run_skill is not None:
        # Handed over as a use_skill result: in the person's own words Azure's filter calls it a jailbreak.
        args = {"name": run_skill.name}
        call = {"id": f"skill_{uuid.uuid4().hex[:12]}", "name": "use_skill", "arguments": args}
        history.append({"role": "assistant", "content": None, "tool_calls": [
            {"id": call["id"], "type": "function",
             "function": {"name": "use_skill", "arguments": json.dumps(args)}}]})
        history.append({"role": "tool", "tool_call_id": call["id"],
                        "content": _for_model(_use_skill(call, skills, emit))})
    tokens = tool_calls = 0
    failing: tuple[str, str] | None = None
    failures = 0
    for _ in range(max_model_calls):
        if tokens >= token_budget:
            return "turn_tokens"
        stop = check_budget() if check_budget is not None else None
        if stop:
            return stop
        prompt = system_prompt(workspace, mode, scratchbook, instructions, toolset.prompt if toolset else "")
        if skills:
            prompt = f"{prompt}\n{skills_mod.prompt_for(skills)}"
        messages = [{"role": "system", "content": prompt}, *history]
        batcher = _DeltaBatcher(emit)
        try:
            schemas = [*TOOL_SCHEMAS, *toolset.schemas] if toolset else TOOL_SCHEMAS
            if skills:
                schemas = [*schemas, skills_mod.SCHEMA]
            reply = await llm(messages, schemas, on_text=batcher.add)
        finally:
            batcher.flush()
        tokens += reply.get("total_tokens", 0)
        content, calls = reply.get("content") or "", reply.get("tool_calls") or []
        batcher.finish(content)
        if not calls:
            history.append({"role": "assistant", "content": content})
            return "completed"
        history.append({"role": "assistant", "content": content or None, "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["raw_arguments"]}}
            for c in calls
        ]})
        stop = None
        # Only the last call can be incomplete when the reply hit the output limit.
        unfinished = calls[-1] if reply.get("truncated") and not calls[-1]["arguments"] else None
        for call in calls:
            if tool_calls >= max_tool_calls:
                stop = "max_tool_calls"  # the unanswered calls are closed by the caller
                break
            tool_calls += 1
            if call is unfinished:
                result = _cut_off(call, emit)
            else:
                result = await _run_tool(call, mode, call_tool, ask_approval, emit, before_write, after_write,
                                         auto_accept, auto_run, toolset, outside, skills)
            history.append({"role": "tool", "tool_call_id": call["id"], "content": _for_model(result)})
            if result.get("ok") is False:
                key = (call["name"], call.get("raw_arguments") or "")
                failures = failures + 1 if key == failing else 1
                failing = key
                if failures >= REPEATED_FAILURES:
                    stop = "repeated_failure"
            else:
                failing, failures = None, 0
        if stop:
            return stop
    return "max_model_calls"
