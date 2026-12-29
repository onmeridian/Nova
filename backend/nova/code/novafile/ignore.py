"""`.novaignore`: gitignore-style patterns for files Nova must never read (no `!` negation)."""

from __future__ import annotations

import re


def parse_patterns(text: str) -> list[str]:
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "!")):
            out.append(line.replace("\\", "/"))
    return out


def _regex(pattern: str) -> re.Pattern:
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z", re.I)


def is_ignored(rel_posix: str, patterns: list[str]) -> bool:
    parts = [p for p in rel_posix.replace("\\", "/").split("/") if p]
    for raw in patterns:
        dir_only = raw.endswith("/")
        pattern = raw.rstrip("/")
        anchored = pattern.startswith("/") or "/" in pattern
        pattern = pattern.lstrip("/")
        if not pattern:
            continue
        regex = _regex(pattern)
        if not anchored:
            names = parts[:-1] if dir_only else parts
            if any(regex.match(name) for name in names):
                return True
            continue
        last = len(parts) - 1 if dir_only else len(parts)
        if any(regex.match("/".join(parts[:i])) for i in range(1, last + 1)):
            return True
    return False
