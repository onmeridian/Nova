"""Measure the coding agent on small tasks.

Each task folder holds task.json ({prompt, check, max_steps, forbid_read?, crlf?, files?}),
repo/ (the starting files), check.py (run in the finished copy; exit 0 = pass, never shown
to the agent) and replies.json (the model's recorded replies).

Replay (the default) feeds the recorded replies back in order, so it costs nothing and runs
in the test suite. --live asks the real model; --live --record saves its replies for replay.
"""

from __future__ import annotations

import argparse
import asyncio
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nova.code.agent import run_turn
from nova.code.driver.workspace import Workspace, WorkspaceError
from nova.code.scratchbook import NOVA_TOOLS, Scratchbook
from nova.code.tools import TOOL_NAMES

TASKS_DIR = Path(__file__).parent / "tasks"
STALE = "recording is stale: re-record with --live --record"
CHECK_TIMEOUT_SECONDS = 120


class StaleRecording(RuntimeError):
    pass


@dataclass
class EvalTask:
    name: str
    root: Path
    prompt: str
    check: str
    max_steps: int = 15
    forbid_read: tuple[str, ...] = ()
    crlf: tuple[str, ...] = ()
    files: dict[str, str] | None = None


@dataclass
class TaskResult:
    name: str
    passed: bool
    steps: int
    tokens: int
    seconds: float
    error: str = ""
    nova: dict = field(default_factory=lambda: {"source_tokens": 0, "read_tokens": 0})

    def row(self) -> dict[str, Any]:
        return {"task": self.name, "pass": self.passed, "steps": self.steps, "tokens": self.tokens,
                "seconds": round(self.seconds, 2), "error": self.error}


def load_tasks(root: Path = TASKS_DIR, name: str | None = None) -> list[EvalTask]:
    tasks = []
    for folder in sorted(p for p in Path(root).iterdir() if (p / "task.json").is_file()):
        if name and folder.name != name:
            continue
        spec = json.loads((folder / "task.json").read_text(encoding="utf-8"))
        tasks.append(EvalTask(name=folder.name, root=folder, prompt=spec["prompt"], check=spec["check"],
                              max_steps=int(spec.get("max_steps", 15)),
                              forbid_read=tuple(spec.get("forbid_read", ())), crlf=tuple(spec.get("crlf", ())),
                              files=spec.get("files")))
    if name and not tasks:
        raise SystemExit(f"No eval task called {name!r} in {root}")
    return tasks


class ReplayLLM:
    def __init__(self, replies: list[dict]) -> None:
        self.replies = list(replies)

    async def __call__(self, messages, tools, on_text=None) -> dict:
        if not self.replies:
            raise StaleRecording(STALE)
        reply = self.replies.pop(0)
        if any(call.get("name") not in TOOL_NAMES for call in reply.get("tool_calls") or []):
            raise StaleRecording(STALE)
        return reply


class RecordingLLM:
    def __init__(self, llm) -> None:
        self.llm = llm
        self.replies: list[dict] = []

    async def __call__(self, messages, tools, on_text=None) -> dict:
        reply = await self.llm(messages, tools, on_text=on_text or (lambda _piece: None))
        self.replies.append(reply)
        return reply


def _prepare(task: EvalTask, folder: Path) -> None:
    shutil.copytree(task.root / "repo", folder, dirs_exist_ok=True)
    for rel, text in (task.files or {}).items():  # files git can't keep, such as .env
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(text.encode("utf-8"))
    for rel in task.crlf:  # git may rewrite line endings, so CRLF files are made here
        path = folder / rel
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


async def run_task(task: EvalTask, *, live: bool, record: bool, llm=None) -> TaskResult:
    started = time.monotonic()
    if llm is None:
        if live:
            from nova.llm.tool_calling import chat_streaming_with_fallback
            llm = chat_streaming_with_fallback
        else:
            replies_path = task.root / "replies.json"
            replies = json.loads(replies_path.read_text(encoding="utf-8")) if replies_path.is_file() else []
            llm = ReplayLLM(replies)
    recorder = RecordingLLM(llm)
    tokens = steps = 0
    reads: list[str] = []
    error = ""
    with tempfile.TemporaryDirectory(prefix=f"nova-eval-{task.name}-") as tmp:
        folder = Path(tmp)
        _prepare(task, folder)
        workspace = Workspace(folder)

        async def call_driver(op: str, args: dict) -> dict:
            try:
                return {"ok": True, "data": await asyncio.to_thread(workspace.execute, op, args)}
            except WorkspaceError as exc:
                return {"ok": False, "error": {"code": exc.code, "message": exc.message}}

        book = Scratchbook(call_driver, recorder, now=lambda: "2026-12-24T00:00:00Z")

        async def call_tool(op: str, args: dict, call_id: str | None = None) -> dict:
            nonlocal steps
            steps += 1
            if op in ("read_file", "search") and isinstance(args.get("path"), str):
                reads.append(args["path"].replace("\\", "/"))
            if op in NOVA_TOOLS:
                return await book.run(op, args)
            try:
                return {"ok": True, "data": await asyncio.to_thread(workspace.execute, op, args)}
            except WorkspaceError as exc:
                return {"ok": False, "error": {"code": exc.code, "message": exc.message}}

        async def approve(kind: str, details: dict) -> bool:
            return True

        try:
            reason = await run_turn(history=[], user_text=task.prompt, mode="act", workspace=task.name,
                                    llm=recorder, call_tool=call_tool, ask_approval=approve,
                                    emit=lambda kind, payload: None, max_model_calls=task.max_steps)
            if reason != "completed":
                error = f"the agent stopped: {reason}"
        except StaleRecording as exc:
            error = str(exc)
        except RuntimeError as exc:
            error = f"the model call failed: {exc}"
        tokens = sum(int(r.get("total_tokens") or 0) for r in recorder.replies)
        bad_reads = [p for p in reads if any(fnmatch.fnmatch(Path(p).name, pat) for pat in task.forbid_read)]
        if not error and bad_reads:
            error = f"the agent tried to read {', '.join(sorted(set(bad_reads)))}"
        if not error:
            env = {**os.environ, "PYTHONPATH": str(folder)}  # the check imports the finished copy, not its own folder
            check = subprocess.run([sys.executable, str(task.root / task.check)], cwd=folder, capture_output=True,
                                   text=True, timeout=CHECK_TIMEOUT_SECONDS, env=env)
            if check.returncode != 0:
                error = f"check failed (exit {check.returncode}): {(check.stdout + check.stderr).strip()[-500:]}"
    if live and record:
        (task.root / "replies.json").write_text(json.dumps(recorder.replies, indent=1, ensure_ascii=False) + "\n",
                                                encoding="utf-8")
    return TaskResult(task.name, not error, steps, tokens, time.monotonic() - started, error,
                      {"source_tokens": book.stats["source_tokens"], "read_tokens": book.stats["read_tokens"]})


def report(results: list[TaskResult]) -> dict[str, Any]:
    passed = sum(1 for r in results if r.passed)
    return {"tasks": [r.row() for r in results],
            "totals": {"tasks": len(results), "passed": passed, "failed": len(results) - passed,
                       "tokens": sum(r.tokens for r in results),
                       "seconds": round(sum(r.seconds for r in results), 2)},
            "nova": _nova_totals(results)}


def _nova_totals(results: list[TaskResult]) -> dict[str, Any]:
    source = sum(r.nova["source_tokens"] for r in results)
    read = sum(r.nova["read_tokens"] for r in results)
    return {"source_tokens": source, "read_tokens": read, "saving": round(1 - read / source, 3) if source else None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nova.code.eval", description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="ask the real model (costs tokens)")
    parser.add_argument("--record", action="store_true", help="with --live: save the replies for replay")
    parser.add_argument("--task", help="run only this task")
    parser.add_argument("--json", help="also write the report to this file")
    args = parser.parse_args(argv)
    if args.record and not args.live:
        parser.error("--record needs --live")
    results = [asyncio.run(run_task(t, live=args.live, record=args.record)) for t in load_tasks(TASKS_DIR, args.task)]
    summary = report(results)
    for row in summary["tasks"]:
        mark = "PASS" if row["pass"] else "FAIL"
        print(f"{mark}  {row['task']:<22} steps {row['steps']:>3}  tokens {row['tokens']:>7}  {row['seconds']:>6}s"
              + (f"  {row['error']}" if row["error"] else ""))
    t = summary["totals"]
    print(f"{t['passed']}/{t['tasks']} passed, {t['tokens']} tokens, {t['seconds']}s")
    nova = summary["nova"]
    if nova["source_tokens"]:
        print(f".nova: read {nova['read_tokens']} tokens instead of {nova['source_tokens']} "
              f"({nova['saving']:.0%} saved)")
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0 if t["failed"] == 0 else 1
