"""Decides which CI checks a change needs, from the module map in modules.json.

    python .github/ci/select_modules.py --base origin/main    # what would run for my branch
    python .github/ci/select_modules.py --all                 # everything

A change to a module runs that module's tests. A change to a shared file, or to a source
file no module claims, runs every module on that side, so nothing goes untested by accident.
The frontend depends on the backend, so a backend change also runs the frontend checks of
the same modules. A frontend change does not run the backend's.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIDES = ("backend", "frontend")


def load_map() -> dict:
    return json.loads(Path(__file__).with_name("modules.json").read_text(encoding="utf-8"))


def _matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatchcase(path, pattern) for pattern in patterns)


def test_patterns(module: dict, side: str) -> list[str]:
    """Repo paths (with wildcards) of a module's tests on one side."""
    if side == "backend":
        return [f"backend/tests/{name}" for name in module["backend_tests"]]
    return [f"frontend/tests/{name}.test.mjs" for name in module["frontend_tests"]]


def test_files(module: dict, side: str) -> list[str]:
    """The module's existing tests, relative to the backend or frontend folder."""
    found = {file for pattern in test_patterns(module, side) for file in ROOT.glob(pattern)}
    return sorted(file.relative_to(ROOT / side).as_posix() for file in found)


def select(changed: list[str] | None, config: dict) -> dict:
    """The checks to run for these changed files; None means everything."""
    modules = config["modules"]
    chosen: dict[str, set[str]] = {side: set() for side in SIDES}
    touched: set[str] = set()

    if changed is None:
        touched = set(SIDES)
        chosen = {side: set(modules) for side in SIDES}

    for path in changed or []:
        if _matches(path, config["shared"]["both"]):
            touched.update(SIDES)
            chosen = {side: set(modules) for side in SIDES}
            continue
        # A module may claim a file under an otherwise ignored folder.
        owners = {name for name, module in modules.items() if _matches(path, module["paths"])}
        if not owners and _matches(path, config["ignored"]):
            continue
        for side in SIDES:
            if not path.startswith(f"{side}/"):
                continue
            touched.add(side)
            testing = {n for n, m in modules.items() if _matches(path, test_patterns(m, side))}
            if _matches(path, config["shared"][side]) or not (owners or testing):
                chosen[side].update(modules)
            chosen[side].update(owners | testing)

    chosen["frontend"] |= chosen["backend"]
    if "backend" in touched:
        touched.add("frontend")

    result: dict = {}
    for side in SIDES:
        jobs = [
            {"module": name, "tests": " ".join(test_files(module, side))}
            for name, module in modules.items()
            if name in chosen[side]
        ]
        result[side] = [job for job in jobs if job["tests"]]
        result[f"{side}_changed"] = side in touched
    return result


def changed_files(base: str) -> list[str] | None:
    """Files that differ from base, or None when base is unknown (a new branch, a force push)."""
    if not base.strip("0"):
        return None
    done = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, "HEAD"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if done.returncode != 0:
        print(f"Cannot compare with {base}, so every check runs: {done.stderr.strip()}")
        return None
    return [path for path in done.stdout.split("\0") if path]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--base", help="commit to compare HEAD with")
    group.add_argument("--all", action="store_true", help="run every check")
    args = parser.parse_args()

    result = select(None if args.all else changed_files(args.base), load_map())
    lines = []
    for side in SIDES:
        names = ", ".join(job["module"] for job in result[side]) or "none"
        lines.append(f"{side.capitalize()} tests: {names}")
    print("\n".join(lines))

    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.writelines(f"{key}={json.dumps(value)}\n" for key, value in result.items())
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write("### Checks for this change\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")


if __name__ == "__main__":
    main()
