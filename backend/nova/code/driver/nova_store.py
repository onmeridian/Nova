"""Everything the driver keeps under .nova/: digests, the search index, the scratchbook, session notes.

The backend makes digests (it has the extractors and the model); the driver only hashes,
hands out file bytes in pieces, writes what it is sent, and answers reads and searches.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable

from nova.code.novafile.format import (
    DOC_EXTENSIONS, NOTE_KINDS, FormatError, add_note, header_text, new_workspace, parse, render, render_chunk,
)
from nova.code.novafile.ignore import is_ignored, parse_patterns
from nova.code.novafile.secrets import redact

MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
SOURCE_PIECE_BYTES = 524_288
STORE_PIECE_BYTES = 600_000  # as JSON on the wire; the driver's messages are limited to 1 MB
MAX_READ_CHUNKS = 8
MAX_SEARCH_RESULTS = 8
MAX_SNIPPET_CHARS = 300
MAX_WORKSPACE_CHARS = 64_000
MAX_NOTE_CHARS = 500
MAX_SESSION_LINE_CHARS = 1000
MAX_LISTED_DIGESTS = 500
MAX_SESSION_NOTES = 50
NOT_A_DOCUMENT = "Use read_file for this file; .nova digests documents (PDF, Word, PowerPoint, Excel, CSV, HTML)."
NOVAIGNORED = "This file is excluded by .novaignore"
GITIGNORE = "index.db\nindex.db-*\nsessions/\ncheckpoints/\n*.part\n"
SHA = re.compile(r"^[0-9a-f]{64}$")
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class NovaError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _one_line(text: str, limit: int) -> str:
    return " ".join(str(text).split())[:limit]


class NovaStore:
    def __init__(self, root: Path, resolve: Callable[[str], tuple[Path, Path]]) -> None:
        self.root = root
        self.resolve = resolve
        self.dir = root / ".nova"
        self.files = self.dir / "files"
        self.workspace_file = self.dir / "workspace.nova"
        self.sessions = self.dir / "sessions"
        self.index_file = self.dir / "index.db"

    # -- helpers ---------------------------------------------------------------
    def _check(self, path: Path) -> Path:
        """Refuse a link (symlink or junction) anywhere from the folder down to `path`: a cloned repo could
        otherwise point .nova, or a file in it, at something outside the folder."""
        current = self.root
        for part in path.relative_to(self.root).parts:
            current = current / part
            if os.path.lexists(current) and (current.is_symlink() or current.resolve() != current):
                raise NovaError("protected_path", ".nova must not contain links (symlinks or junctions).")
        return path

    def _ensure(self) -> None:
        self._check(self.dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        ignore = self._check(self.dir / ".gitignore")
        if not ignore.exists():
            ignore.write_bytes(GITIGNORE.encode())

    def _document(self, path: str) -> tuple[Path, Path]:
        full, rel = self.resolve(path)
        if not full.is_file():
            raise NovaError("not_found", f"{path} doesn't exist.")
        if full.suffix.lower() not in DOC_EXTENSIONS:
            raise NovaError("not_a_document", NOT_A_DOCUMENT)
        ignore = self.root / ".novaignore"
        if ignore.is_file() and is_ignored(rel.as_posix(), parse_patterns(ignore.read_text(errors="replace"))):
            raise NovaError("novaignored", NOVAIGNORED)
        if full.stat().st_size > MAX_DOCUMENT_BYTES:
            raise NovaError("too_large", f"{path} is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB, "
                                         "too large to digest.")
        return full, rel

    @staticmethod
    def _sha(sha256: str) -> str:
        if not isinstance(sha256, str) or not SHA.match(sha256):
            raise NovaError("bad_arguments", "sha256 must be 64 lowercase hex characters.")
        return sha256

    def _digest_path(self, sha256: str) -> Path:
        sha = self._sha(sha256)
        return self._check(self.files / sha[:2] / f"{sha}.nova")

    @staticmethod
    def _redact_digest(digest):
        digest.summary = redact(digest.summary)
        for name in ("outline", "facts", "tables"):
            setattr(digest, name, [redact(item) for item in getattr(digest, name)])
        digest.extra = [(name, redact(body)) for name, body in digest.extra]
        for chunk in digest.chunks:
            chunk.text = redact(chunk.text)
            chunk.section = redact(chunk.section) if chunk.section else chunk.section
        return digest

    def _load(self, sha256: str):
        path = self._digest_path(sha256)
        if not path.is_file():
            raise NovaError("not_digested", "There is no digest for this file yet.")
        try:
            digest = parse(path.read_bytes().decode("utf-8"))
        except (FormatError, UnicodeDecodeError):
            raise NovaError("bad_digest", "The stored digest can't be read; refresh it.") from None
        # Digests may arrive through git from anyone: check them and mask secrets again on every read.
        if digest.header.get("sha256") != sha256 or digest.header.get("kind") != "digest":
            raise NovaError("bad_digest", "The stored digest doesn't belong to this file; refresh it.")
        return self._redact_digest(digest)

    # -- the search index --------------------------------------------------------
    @contextlib.contextmanager
    def _index(self):
        self._ensure()
        self._check(self.index_file)
        for attempt in range(2):
            fresh = not self.index_file.exists()
            conn = sqlite3.connect(self.index_file)
            try:
                conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5("
                             "text, sha256 UNINDEXED, source UNINDEXED, chunk UNINDEXED, page UNINDEXED, "
                             "tokenize='porter unicode61')")
                if fresh:
                    self._rebuild(conn)
                break
            except sqlite3.DatabaseError:
                conn.close()
                if attempt:
                    raise NovaError("index_failed", "The .nova search index can't be opened.") from None
                for leftover in self.dir.glob("index.db*"):
                    leftover.unlink(missing_ok=True)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _rebuild(self, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM chunks")
        for path in sorted(self.files.rglob("*.nova")) if self.files.is_dir() else []:
            try:
                digest = parse(self._check(path).read_bytes().decode("utf-8"))
            except (FormatError, UnicodeDecodeError, NovaError, OSError):
                continue  # one bad or crafted file must not empty the index for everyone
            if digest.header.get("sha256") == path.stem:
                self._index_digest(conn, self._redact_digest(digest))

    @staticmethod
    def _index_digest(conn: sqlite3.Connection, digest) -> None:
        sha, source = digest.header.get("sha256"), digest.header.get("source")
        if not isinstance(sha, str) or not SHA.match(sha) or not isinstance(source, str):
            return
        conn.execute("DELETE FROM chunks WHERE sha256 = ?", (sha,))
        conn.executemany("INSERT INTO chunks (text, sha256, source, chunk, page) VALUES (?, ?, ?, ?, ?)",
                         [("\n".join(filter(None, [c.section, c.text])), sha, source, c.id, c.page)
                          for c in digest.chunks])

    # -- ops ---------------------------------------------------------------------
    def lookup(self, path: str) -> dict:
        full, rel = self._document(path)
        data = full.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        return {"path": rel.as_posix(), "sha256": sha, "bytes": len(data), "digested": self._digest_path(sha).is_file()}

    def source(self, path: str, offset: int = 0) -> dict:
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise NovaError("bad_arguments", "offset must be a whole number of bytes, 0 or more.")
        full, _ = self._document(path)
        data = full.read_bytes()
        piece = data[offset:offset + SOURCE_PIECE_BYTES]
        end = offset + len(piece)
        return {"data": base64.b64encode(piece).decode("ascii"), "offset": offset,
                "next_offset": end if end < len(data) else None, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}

    def store(self, sha256: str, text: str, part: int = 0, final: bool = True) -> dict:
        target = self._digest_path(sha256)
        if not isinstance(text, str):
            raise NovaError("bad_arguments", "text must be a string.")
        if len(json.dumps(text, ensure_ascii=False).encode("utf-8")) > STORE_PIECE_BYTES:
            raise NovaError("too_large", f"Send digests in pieces of at most {STORE_PIECE_BYTES:,} bytes.")
        self._ensure()
        self._check(target.parent.parent)
        target.parent.mkdir(parents=True, exist_ok=True)
        pending = self._check(target.with_name(target.name + ".part"))
        if part == 0:
            pending.write_bytes(text.encode("utf-8"))
        elif pending.is_file():
            with pending.open("ab") as handle:
                handle.write(text.encode("utf-8"))
        else:
            raise NovaError("bad_arguments", "Send part 0 first.")
        if not final:
            return {"sha256": sha256, "part": part}
        whole = pending.read_bytes().decode("utf-8")
        pending.unlink()
        try:
            digest = parse(whole)
        except FormatError as exc:
            raise NovaError("bad_digest", f"That isn't a .nova digest: {exc}") from None
        if digest.header.get("sha256") != sha256:
            raise NovaError("bad_digest", "The digest's sha256 doesn't match the file it is stored for.")
        self._redact_digest(digest)
        tmp = self._check(target.with_name(target.name + ".tmp"))
        tmp.write_bytes(render(digest).encode("utf-8"))
        os.replace(tmp, target)
        with self._index() as conn:
            self._index_digest(conn, digest)
        return {"sha256": sha256, "chunks": len(digest.chunks), "digest_tokens": digest.header.get("digest_tokens")}

    def read(self, sha256: str, level: str = "summary", chunks: list | None = None) -> dict:
        digest = self._load(sha256)
        missing: list[str] = []
        if level == "summary":
            text = header_text(digest)
        elif level == "chunks":
            if not isinstance(chunks, list) or not chunks or not all(isinstance(c, str) for c in chunks):
                raise NovaError("bad_arguments", "chunks must be a list of chunk ids such as [\"c3\"].")
            if len(chunks) > MAX_READ_CHUNKS:
                raise NovaError("bad_arguments", f"Ask for at most {MAX_READ_CHUNKS} chunks at a time.")
            by_id = {c.id: c for c in digest.chunks}
            missing = [c for c in chunks if c not in by_id]
            text = "\n".join(render_chunk(by_id[c]) for c in chunks if c in by_id)
        else:
            raise NovaError("bad_arguments", "level must be summary or chunks.")
        h = digest.header
        return {"text": text, "source": h.get("source", ""), "source_tokens": h.get("source_tokens", 0),
                "digest_tokens": h.get("digest_tokens", 0), "missing": missing}

    def search(self, query: str) -> dict:
        words = re.findall(r"\w+", query if isinstance(query, str) else "")
        if not words:
            return {"results": []}
        match = " ".join('"' + w.replace('"', '""') + '"' for w in words)
        with self._index() as conn:
            try:
                rows = conn.execute(
                    "SELECT source, sha256, chunk, page, snippet(chunks, 0, '', '', '…', 48) FROM chunks "
                    "WHERE chunks MATCH ? ORDER BY bm25(chunks) LIMIT ?", (match, MAX_SEARCH_RESULTS)).fetchall()
            except sqlite3.OperationalError:
                rows = []
        return {"results": [{"source": s, "sha256": sha, "chunk": c, "page": p,
                             "snippet": " ".join(str(snip).split())[:MAX_SNIPPET_CHARS]}
                            for s, sha, c, p, snip in rows]}

    def forget(self, sha256: str) -> dict:
        path = self._digest_path(sha256)
        removed = path.is_file()
        path.unlink(missing_ok=True)
        with self._index() as conn:
            conn.execute("DELETE FROM chunks WHERE sha256 = ?", (sha256,))
        return {"removed": removed}

    def note(self, kind: str, text: str) -> dict:
        if kind not in NOTE_KINDS:
            raise NovaError("bad_arguments", f"kind must be one of: {', '.join(NOTE_KINDS)}.")
        if not isinstance(text, str) or not text.strip():
            raise NovaError("bad_arguments", "A note needs some text.")
        self._ensure()
        self._check(self.workspace_file)
        current = self.workspace_file.read_bytes().decode("utf-8", "replace") if self.workspace_file.is_file() else ""
        updated = add_note(current or new_workspace(), kind, redact(_one_line(text, MAX_NOTE_CHARS)))
        self.workspace_file.write_bytes(updated.encode("utf-8"))
        return {"kind": kind}

    def workspace_read(self) -> dict:
        if self._check(self.workspace_file).is_file():  # it may come from a cloned repo: mask secrets on read too
            return {"text": redact(self.workspace_file.read_bytes().decode("utf-8", "replace")), "exists": True}
        return {"text": new_workspace(), "exists": False}

    def workspace_write(self, text: str) -> dict:
        if not isinstance(text, str):
            raise NovaError("bad_arguments", "text must be a string.")
        if len(text) > MAX_WORKSPACE_CHARS:
            raise NovaError("too_large", f"The scratchbook is limited to {MAX_WORKSPACE_CHARS:,} characters.")
        self._ensure()
        self._check(self.workspace_file)
        data = redact(text).encode("utf-8")
        self.workspace_file.write_bytes(data)
        return {"bytes": len(data)}

    def session_note(self, session_id: str, line: str) -> dict:
        if not isinstance(session_id, str) or not SESSION_ID.match(session_id):
            raise NovaError("bad_arguments", "session_id may only use letters, digits, _ and -.")
        if not isinstance(line, str) or not line.strip():
            raise NovaError("bad_arguments", "A session note needs some text.")
        self._ensure()
        self._check(self.sessions)
        self.sessions.mkdir(exist_ok=True)
        path = self._check(self.sessions / f"{datetime.now().strftime('%Y-%m-%d')}-{session_id}.nova")
        if not path.exists():
            header = json.dumps({"kind": "session", "session_id": session_id})
            path.write_bytes(f"%NOVA 1\n{header}\n## notes\n".encode())
        with path.open("ab") as handle:
            handle.write((redact(_one_line(line, MAX_SESSION_LINE_CHARS)) + "\n").encode("utf-8"))
        return {"file": f".nova/sessions/{path.name}"}

    def list(self) -> dict:
        for path in (self.dir, self.files, self.sessions, self.workspace_file):
            self._check(path)
        digests = []
        for path in self.files.rglob("*.nova") if self.files.is_dir() else []:
            try:
                with self._check(path).open("rb") as handle:
                    handle.readline()
                    header = json.loads(handle.readline().decode("utf-8"))
            except (OSError, ValueError, NovaError):
                continue
            if not isinstance(header, dict) or not isinstance(header.get("source"), str) \
                    or header.get("sha256") != path.stem:
                continue
            digests.append({key: header.get(key) for key in
                            ("source", "sha256", "source_tokens", "digest_tokens", "created")})
        digests.sort(key=lambda d: str(d.get("created") or ""), reverse=True)
        notes: list[str] = []
        today = datetime.now().strftime("%Y-%m-%d")
        todays = sorted(self.sessions.glob(f"{today}-*.nova"), key=lambda p: p.stat().st_mtime) \
            if self.sessions.is_dir() else []
        if todays:
            lines = todays[-1].read_bytes().decode("utf-8", "replace").splitlines()
            body = lines[lines.index("## notes") + 1:] if "## notes" in lines else []
            notes = [line for line in body if line.strip()][-MAX_SESSION_NOTES:]
        return {"digests": digests[:MAX_LISTED_DIGESTS], "session_notes": notes,
                "workspace_exists": self.workspace_file.is_file()}
