"""Runs ruff on the backend, reporting only problems on lines this change added.

    python .github/ci/lint_changed.py --base origin/main

The code has older warnings, so a full run would block every change. Syntax errors and
undefined names are reported anywhere.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALWAYS = "E9,F63,F7,F82"
# B008 flags FastAPI's own Depends(...) style.
RULES = ["--select", "E4,E7,E9,F,B", "--ignore", "B008"]


def added_lines(diff: str) -> dict[str, set[int]]:
    """Line numbers each file gained, from a `git diff --unified=0`."""
    lines: dict[str, set[int]] = {}
    current: set[int] = set()
    for row in diff.splitlines():
        if row.startswith("+++ "):
            current = lines.setdefault(row[4:].removeprefix("b/").rstrip("\t"), set())
        elif match := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", row):
            start, count = int(match[1]), int(match[2] or 1)
            current.update(range(start, start + count))
    lines.pop("/dev/null", None)
    return lines


def ruff(*args: str) -> list[dict]:
    done = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--output-format", "json", *args],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if done.returncode not in (0, 1):
        sys.exit(done.stderr)
    return json.loads(done.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="commit to compare HEAD with")
    base = parser.parse_args().base

    found = ruff("--select", ALWAYS, "backend")
    diff = subprocess.run(
        ["git", "-c", "core.quotepath=off", "diff", "--unified=0", "--no-color", "--diff-filter=AMR",
         base, "HEAD", "--", "backend/*.py"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if diff.returncode == 0:
        lines = added_lines(diff.stdout)
        if lines:
            found += [
                item for item in ruff(*RULES, *lines)
                if item["location"]["row"]
                in lines.get(Path(item["filename"]).resolve().relative_to(ROOT).as_posix(), ())
            ]
    else:
        print(f"Cannot compare with {base}, so only serious problems are checked.")

    problems = {
        (Path(i["filename"]).resolve().relative_to(ROOT).as_posix(), i["location"]["row"], i["code"] or "syntax", i["message"])
        for i in found
    }
    for path, row, code, message in sorted(problems):
        print(f"::error file={path},line={row}::{code} {message}")
    print(f"{len(problems)} lint problem(s) in this change.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
