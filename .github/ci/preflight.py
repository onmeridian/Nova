"""Runs the checks GitHub runs, on this machine. The pre-push hook calls it before every push.

    python .github/ci/preflight.py          # check my commits
    python .github/ci/preflight.py --all    # every check, every module

Which checks a change needs comes from select_modules.py, as on GitHub. The backend needs
backend/.venv (or NOVA_PYTHON set to another Python with requirements.txt installed), the
frontend needs node_modules. A missing one stops the push instead of skipping its checks.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from select_modules import ROOT, SIDES, changed_files, load_map, select

CI = ROOT / ".github" / "ci"
# Git sets GIT_DIR and others for hooks; tests that create their own repositories must not see them.
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"PYTHONUTF8": "1"}
NONE = "0" * 40
# The git user.name of the people who may push without the local checks. GitHub still runs its own.
MAY_SKIP = {"uday-8898", "vinaysaraswat2001"}


def git(*args: str, env: dict | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, env=env or ENV, capture_output=True, text=True,
                          encoding="utf-8", check=False)
    return done.stdout.strip() if done.returncode == 0 else ""


def may_skip(user: str) -> bool:
    return user.strip().lower() in MAY_SKIP


def push_problem(refs: str, head: str) -> str | None:
    """Why the checks would not cover this push; refs is what git gives a pre-push hook."""
    for line in refs.splitlines():
        local_ref, local_sha, *_ = line.split()
        if local_sha != NONE and git("rev-parse", f"{local_sha}^{{commit}}") != head:
            return f"{local_ref} is not what you have checked out. Switch to it, then push."
    if git("status", "--porcelain", "--untracked-files=all"):
        return ("you have uncommitted changes, so the checks would not test what is pushed.\n"
                "Commit them or run `git stash -u`, then push.")
    return None


def backend_python() -> str | None:
    choices = [os.getenv("NOVA_PYTHON"), *(ROOT / "backend/.venv" / p for p in ("Scripts/python.exe", "bin/python"))]
    for python in filter(None, choices):
        if Path(python).is_file():
            probe = subprocess.run([str(python), "-c", "import crewai, fastapi, importlinter, mcp, pytest, ruff"],
                                   env=ENV, capture_output=True, check=False)
            if probe.returncode == 0:
                return str(python)
    return None


def run(name: str, command: list[str], folder: Path) -> bool:
    started = time.time()
    done = subprocess.run(command, cwd=folder, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", check=False)
    ok = done.returncode == 0
    report = "" if ok else done.stdout[-6000:] + "\n"
    print(f"{report}{'PASS' if ok else 'FAIL'}  {name} ({time.time() - started:.0f}s)", flush=True)
    return ok


def test_list(jobs: list[dict]) -> list[str]:
    return sorted({test for job in jobs for test in job["tests"].split()})


def backend_checks(jobs: list[dict], base: str) -> bool:
    python = backend_python()
    if python is None:
        print("FAIL  Backend: its packages are not installed. In backend/, create .venv and run\n"
              "      pip install -r requirements.txt in it (see README.md).", flush=True)
        return False
    linter = "from importlinter.cli import lint_imports_command as run; run()"
    results = [
        run("Backend lint", [python, str(CI / "lint_changed.py"), "--base", base], ROOT),
        run("Backend layer rules", [python, "-c", linter], ROOT / "backend"),
        run("Backend smoke test", [python, "scripts/smoke_check.py"], ROOT / "backend"),
    ]
    # Like on GitHub: no point testing an app that does not start.
    if results[-1] and jobs:
        results.append(run("Backend tests", [python, "-m", "pytest", "-q", *test_list(jobs)], ROOT / "backend"))
    return all(results)


def frontend_checks(jobs: list[dict]) -> bool:
    folder, node = ROOT / "frontend", shutil.which("node")
    modules = folder / "node_modules"
    if node is None or not (modules / "vite").is_dir():
        print("FAIL  Frontend: its packages are not installed. Run `npm ci` in frontend/.", flush=True)
        return False
    results = [
        run("Frontend lint", [node, str(modules / "eslint/bin/eslint.js"), ".", "--quiet"], folder),
        run("Frontend types", [node, str(modules / "typescript/bin/tsc")], folder),
        run("Frontend build", [node, str(modules / "vite/bin/vite.js"), "build"], folder),
    ]
    if jobs:
        results.append(run("Frontend tests", [node, "--test", *test_list(jobs)], folder))
    return all(results)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="run every check")
    parser.add_argument("--hook", action="store_true", help="called by git, which describes the push on stdin")
    args = parser.parse_args()
    # Windows consoles may not print the symbols in test reports.
    sys.stdout.reconfigure(errors="replace")

    if args.hook:
        refs = sys.stdin.read()
        if not any(line.split()[1] != NONE for line in refs.splitlines()):
            return 0  # only deleting branches, or nothing to push
        # `git -c nova.skip=true push` reaches this hook through a GIT_ variable, so read it with those.
        if git("config", "--bool", "nova.skip", env=dict(os.environ)) == "true":
            user = git("config", "user.name")
            if may_skip(user):
                print(f"Preflight skipped by {user}. GitHub still runs its checks.")
                return 0
            print(f"Only {' and '.join(sorted(MAY_SKIP))} may skip the preflight, so it runs.")
        problem = push_problem(refs, git("rev-parse", "HEAD"))
        if problem:
            print(f"Push stopped: {problem}")
            return 1

    base = git("merge-base", "origin/main", "HEAD") or NONE
    result = select(None if args.all else changed_files(base), load_map())
    print("Preflight: running the checks GitHub will run.", flush=True)
    for side in SIDES:
        print(f"  {side}: {', '.join(job['module'] for job in result[side]) or 'no module tests'}", flush=True)

    ok = run("Nothing private or half-merged", [sys.executable, str(CI / "sanity.py"), "--base", base], ROOT)
    tests = [sys.executable, "-m", "unittest", "discover", "-s", str(CI), "-p", "test_*.py"]
    ok = run("CI scripts", tests, ROOT) and ok
    with ThreadPoolExecutor() as pool:
        sides = []
        if result["backend_changed"]:
            sides.append(pool.submit(backend_checks, result["backend"], base))
        if result["frontend_changed"]:
            sides.append(pool.submit(frontend_checks, result["frontend"]))
        # Collect every result first, so a failure on one side never hides the other's.
        outcomes = [side.result() for side in sides]
        ok = all(outcomes) and ok

    print("Preflight passed." if ok else "Preflight failed. Fix the FAIL lines above.")
    if args.hook and not ok:
        print("Nothing was pushed.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
