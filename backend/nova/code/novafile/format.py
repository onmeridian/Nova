"""Digest format v1: a `%NOVA 1` line, one JSON header line, then `## <section>` blocks.

Lines inside a section that could be read as structure (a `## ` heading, a chunk line,
or a line starting with a backslash) are written with a leading backslash.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

FORMAT_LINE = "%NOVA 1"
DOC_EXTENSIONS = frozenset({".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".csv", ".html", ".htm"})
STANDARD_SECTIONS = ("summary", "outline", "facts", "tables")
CHUNK_LINE = re.compile(r"^\[(c\d+)(?: p(\d+))?(?: §(.*?))? (\d+)t\]$")

WORKSPACE_SECTIONS = ("overview", "decisions", "conventions", "commands", "pitfalls", "todo")
NOTE_KINDS = {"decision": "decisions", "convention": "conventions", "command": "commands",
              "pitfall": "pitfalls", "todo": "todo"}


class FormatError(ValueError):
    pass


def approx_tokens(text: str) -> int:
    return (len(text) + 3) // 4


@dataclass
class DigestChunk:
    id: str
    page: int | None
    section: str | None
    tokens: int
    text: str


@dataclass
class Digest:
    header: dict
    summary: str = ""
    outline: list[str] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    chunks: list[DigestChunk] = field(default_factory=list)
    extra: list[tuple[str, str]] = field(default_factory=list)  # unknown sections, kept in order


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _esc(line: str) -> str:
    if line.startswith(("## ", "\\")) or CHUNK_LINE.match(line):
        return "\\" + line
    return line


def _unesc(line: str) -> str:
    return line[1:] if line.startswith("\\") else line


def _block(text: str) -> list[str]:
    return [_esc(line) for line in text.split("\n")] if text else []


def _chunk_line(c: DigestChunk) -> str:
    parts = [c.id]
    if c.page is not None:
        parts.append(f"p{c.page}")
    if c.section:
        parts.append("§" + _one_line(c.section.replace("]", ")")))
    return "[" + " ".join(parts) + f" {int(c.tokens)}t]"


def render_chunk(c: DigestChunk) -> str:
    """One chunk as it appears in a digest: its line, then its text."""
    return "\n".join([_chunk_line(c), *_block(c.text)])


def _head(d: Digest) -> list[str]:
    lines = [FORMAT_LINE, json.dumps(d.header, ensure_ascii=False), "## summary", *_block(d.summary)]
    for name in ("outline", "facts", "tables"):
        lines.append(f"## {name}")
        lines.extend(_esc(_one_line(item)) for item in getattr(d, name))
    for name, text in d.extra:
        lines.extend([f"## {name}", *_block(text)])
    return lines


def header_text(d: Digest) -> str:
    """Layer 1: everything except the chunks."""
    return "\n".join(_head(d)) + "\n"


def render(d: Digest) -> str:
    lines = _head(d) + ["## chunks"]
    for c in d.chunks:
        lines.append(_chunk_line(c))
        lines.extend(_block(c.text))
    return "\n".join(lines) + "\n"


def _split(text: str) -> tuple[dict, list[tuple[str, list[str]]]]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if len(lines) < 2 or lines[0].strip() != FORMAT_LINE:
        raise FormatError("Not a .nova file of a version this reader knows (expected %NOVA 1).")
    try:
        header = json.loads(lines[1])
    except ValueError:
        raise FormatError("The .nova header is not valid JSON.") from None
    if not isinstance(header, dict):
        raise FormatError("The .nova header must be a JSON object.")
    sections: list[tuple[str, list[str]]] = []
    for line in lines[2:]:
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif sections:
            sections[-1][1].append(line)
        elif line.strip():
            raise FormatError("Text before the first section.")
    return header, sections


def parse(text: str) -> Digest:
    header, sections = _split(text)
    d = Digest(header=header)
    for name, body in sections:
        if name == "summary":
            d.summary = "\n".join(_unesc(line) for line in body)
        elif name in ("outline", "facts", "tables"):
            setattr(d, name, [_unesc(line) for line in body if line.strip()])
        elif name == "chunks":
            texts: list[list[str]] = []
            for line in body:
                m = CHUNK_LINE.match(line)
                if m:
                    d.chunks.append(DigestChunk(m.group(1), int(m.group(2)) if m.group(2) else None,
                                                m.group(3) or None, int(m.group(4)), ""))
                    texts.append([])
                elif texts:
                    texts[-1].append(_unesc(line))
            for chunk, lines in zip(d.chunks, texts, strict=True):
                chunk.text = "\n".join(lines)
        else:
            d.extra.append((name, "\n".join(_unesc(line) for line in body)))
    return d


# -- workspace.nova -------------------------------------------------------------
def new_workspace() -> str:
    lines = [FORMAT_LINE, json.dumps({"kind": "workspace"})]
    for name in WORKSPACE_SECTIONS:
        lines.extend([f"## {name}", ""])
    return "\n".join(lines)


def add_note(workspace_text: str, kind: str, note: str) -> str:
    section = NOTE_KINDS.get(kind)
    if section is None:
        raise ValueError(f"kind must be one of: {', '.join(NOTE_KINDS)}")
    bullet = "- " + _one_line(note)
    lines = (workspace_text or new_workspace()).rstrip("\n").split("\n")
    try:
        start = lines.index(f"## {section}")
    except ValueError:
        return "\n".join([*lines, f"## {section}", bullet, ""]) + "\n"
    end = start + 1
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    last = end
    while last > start + 1 and not lines[last - 1].strip():
        last -= 1
    lines.insert(last, bullet)
    return "\n".join(lines) + "\n"
