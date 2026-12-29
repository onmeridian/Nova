"""Stops things that should never be pushed: merge-conflict text, private files and keys.

    python .github/ci/sanity.py --base origin/main
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

from lint_changed import added_lines

ROOT = Path(__file__).resolve().parents[2]
PRIVATE_FILE = re.compile(r"(^|/)(\.env(\.(?!example$)[^/]+)?|id_(rsa|ed25519)|[^/]+\.(pem|pfx|p12))$")
KEYS = re.compile(
    r"gh[pousr]_[A-Za-z0-9]{36}|github_pat_\w{40,}|AKIA[0-9A-Z]{16}|AIza[\w-]{35}|xox[abp]-[\w-]{20,}"
    r"|sk-[A-Za-z0-9_-]{32,}|AccountKey=[A-Za-z0-9+/=]{40,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    ).stdout


def is_test(path: str) -> bool:
    """Tests hold made-up keys on purpose."""
    return "tests" in PurePosixPath(path).parts


def find_problems(files: list[str], contents: dict[str, str], added: dict[str, set[int]]) -> list[str]:
    problems = [f"{path}: this kind of file holds secrets and must not be committed" for path in files
                if PRIVATE_FILE.search(path)]
    for path, text in contents.items():
        lines = text.splitlines()
        marks = [n for n, line in enumerate(lines, 1) if re.match(r"(<{7}|>{7})( |$)", line)]
        problems += [f"{path}:{n}: merge-conflict text" for n in marks]
        if not is_test(path):
            problems += [f"{path}:{n}: looks like a real key" for n in sorted(added.get(path, ()))
                         if n <= len(lines) and KEYS.search(lines[n - 1])]
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="commit to compare HEAD with")
    base = parser.parse_args().base

    files = git("ls-files", "-z").split("\0")[:-1]
    try:
        diff = git("diff", "--unified=0", "--no-color", "--no-renames", "--diff-filter=AM", base, "HEAD")
        changed = git("diff", "--name-only", "-z", "--no-renames", "--diff-filter=AM", base, "HEAD").split("\0")[:-1]
    except subprocess.CalledProcessError:
        print(f"Cannot compare with {base}, so every file is checked for conflict text.")
        diff, changed = "", files
    contents = {p: (ROOT / p).read_text(encoding="utf-8", errors="replace") for p in changed if (ROOT / p).is_file()}
    problems = find_problems(files, contents, added_lines(diff))
    print("\n".join(problems) or "Nothing private or half-merged in this change.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
