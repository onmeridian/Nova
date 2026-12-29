"""File and command operations confined to one folder.

Every path is resolved (following symlinks) and must stay inside the root.
Secret files and git internals are never read or written.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import signal
import re
import subprocess
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from nova.code.eol import eol as _eol
from nova.code.eol import to_crlf as _to_crlf

MAX_OUTPUT_CHARS = 20_000
MAX_READ_BYTES = 2_000_000
MAX_SEARCH_MATCHES = 200
MAX_LIST_ENTRIES = 500
DEFAULT_COMMAND_SECONDS = 600  # installs and builds take minutes
MAX_COMMAND_SECONDS = 900
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", ".pytest_cache"}
BINARY_SNIFF_BYTES = 8192
_UNSET = object()  # expected_sha256 not given: no check
PROTECTED_NAMES = ("*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*")
PROTECTED_DIRS = (".git", ".nova")  # git internals; Nova's own checkpoints and scratch
CHECKPOINT_ROOT = ".nova/checkpoints"
MAX_CHECKPOINT_FILE_BYTES = 50 * 1024 * 1024
CHECKPOINT_RETENTION = timedelta(days=7)
CHECKPOINT_ID = re.compile(r"^ck_[0-9a-f]{16}$")


from nova.code.driver.git_ops import REPO_LOCATION_VARS, GitError, GitOps  # noqa: E402
from nova.code.driver.nova_store import NovaError, NovaStore  # noqa: E402

class WorkspaceError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _is_protected(rel: Path) -> bool:
    """Secrets (.env*, keys), git internals and .nova at any depth, in any letter case."""
    parts = [part.casefold() for part in rel.parts]
    if any(d in parts for d in PROTECTED_DIRS):
        return True
    name = parts[-1] if parts else ""
    return name.startswith(".env") or any(fnmatch.fnmatch(name, pattern) for pattern in PROTECTED_NAMES)


def _tail(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT_CHARS else "…(earlier output cut)…\n" + text[-MAX_OUTPUT_CHARS:]


class Workspace:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise WorkspaceError("not_a_folder", f"{root} is not a folder.")

    # -- paths -------------------------------------------------------------
    def _resolve(self, path: str, allow_secrets: bool = False, allow_nova: bool = False) -> tuple[Path, Path]:
        if not isinstance(path, str) or not path.strip():
            raise WorkspaceError("bad_arguments", "A path is required.")
        candidate = Path(path.replace("\\", "/"))
        full = (candidate if candidate.is_absolute() else self.root / candidate).resolve()
        try:
            rel = full.relative_to(self.root)
        except ValueError:
            raise WorkspaceError("outside_workspace", f"{path} is outside the workspace folder.") from None
        parts = {part.casefold() for part in rel.parts}
        allowed = allow_secrets and ".git" not in parts and (allow_nova or ".nova" not in parts)
        if _is_protected(rel) and not allowed:
            raise WorkspaceError("protected_path", f"{path} is protected and can't be read or changed.")
        return full, rel

    @staticmethod
    def _show(rel: Path) -> str:
        return rel.as_posix() or "."

    @staticmethod
    def _is_link(path: Path) -> bool:
        """Symlinks and Windows junctions: walking never follows them, in or out of the folder."""
        try:
            return path.is_symlink() or path.resolve() != path
        except OSError:
            return True

    def kill(self, proc: subprocess.Popen) -> None:
        """Stop a running command and everything it started."""
        proc._nova_killed = True  # type: ignore[attr-defined]
        _kill_tree(proc)

    # -- operations --------------------------------------------------------
    def list_dir(self, path: str = ".", depth: int = 2) -> dict:
        full, _ = self._resolve(path) if path not in (".", "", "./") else (self.root, Path("."))
        if not full.is_dir():
            raise WorkspaceError("not_a_folder", f"{path} is not a folder.")
        depth = max(1, min(int(depth), 4))
        entries: list[dict] = []
        truncated = False

        def walk(folder: Path, level: int) -> None:
            nonlocal truncated
            for child in sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if len(entries) >= MAX_LIST_ENTRIES:
                    truncated = True
                    return
                rel = child.relative_to(self.root)
                if child.name in SKIP_DIRS or _is_protected(rel) or self._is_link(child):
                    continue
                if child.is_dir():
                    entries.append({"path": rel.as_posix() + "/", "type": "dir"})
                    if level < depth:
                        walk(child, level + 1)
                else:
                    entries.append({"path": rel.as_posix(), "type": "file", "size": child.stat().st_size})

        walk(full, 1)
        return {"entries": entries, "truncated": truncated}

    def read_file(self, path: str, start_line: Optional[int] = None, end_line: Optional[int] = None) -> dict:
        full, rel = self._resolve(path)
        if not full.is_file():
            raise WorkspaceError("not_found", f"{path} does not exist.")
        if full.stat().st_size > MAX_READ_BYTES:
            raise WorkspaceError("too_large", f"{path} is larger than 2 MB; read a line range instead.")
        data = full.read_bytes()
        base = {"path": self._show(rel), "sha256": _sha(data)}
        if b"\0" in data[:BINARY_SNIFF_BYTES]:
            return {**base, "content": "", "binary": True, "utf8": False, "eol": "none",
                    "start_line": 0, "end_line": 0, "total_lines": 0}
        try:
            text, utf8 = data.decode("utf-8"), True
        except UnicodeDecodeError:
            text, utf8 = data.decode("utf-8", errors="replace"), False
        lines = text.splitlines(keepends=True)
        start = max(1, int(start_line or 1))
        end = min(len(lines), int(end_line or len(lines)))
        return {**base, "content": "".join(lines[start - 1:end]), "binary": False, "utf8": utf8,
                "eol": _eol(text), "start_line": start, "end_line": end, "total_lines": len(lines)}

    def search(self, pattern: str, path: str = ".", glob: Optional[str] = None) -> dict:
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise WorkspaceError("bad_arguments", f"Invalid search pattern: {exc}") from None
        base, _ = self._resolve(path) if path not in (".", "", "./") else (self.root, Path("."))
        matches: list[dict] = []
        for folder, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not self._is_link(Path(folder) / d))
            for name in sorted(files):
                file = Path(folder) / name
                rel = file.relative_to(self.root)
                if _is_protected(rel) or (glob and not fnmatch.fnmatch(name, glob)) or self._is_link(file):
                    continue
                try:
                    if file.stat().st_size > MAX_READ_BYTES:
                        continue
                    text = file.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for number, line in enumerate(text.splitlines(), 1):
                    if regex.search(line):
                        matches.append({"path": rel.as_posix(), "line": number, "text": line[:300]})
                        if len(matches) >= MAX_SEARCH_MATCHES:
                            return {"matches": matches, "truncated": True}
        return {"matches": matches, "truncated": False}

    @staticmethod
    def _check_expected(full: Path, path: str, expected) -> None:
        """expected: _UNSET = no check, "" = must not exist, hex = current bytes must hash to it."""
        if expected is _UNSET or expected is None:
            return
        if full.is_file():
            current = _sha(full.read_bytes())
        else:
            current = "not-a-file" if full.exists() else ""
        if current != expected:
            raise WorkspaceError("changed_on_disk", f"{path} changed on disk since it was read; read it again.")

    def write_file(self, path: str, content: str, expected_sha256=_UNSET) -> dict:
        full, rel = self._resolve(path)
        if not isinstance(content, str):
            raise WorkspaceError("bad_arguments", "content must be text.")
        self._check_expected(full, path, expected_sha256)
        full.parent.mkdir(parents=True, exist_ok=True)
        existed = full.exists()
        if existed and "\r" not in content and _file_eol(full) == "crlf":
            content = _to_crlf(content)  # LF text over a CRLF file keeps the file's endings
        data = content.encode("utf-8")
        full.write_bytes(data)  # otherwise exactly as given
        return {"path": self._show(rel), "created": not existed, "bytes": len(data), "sha256": _sha(data)}

    def edit_file(self, path: str, old_text: str, new_text: str, expected_sha256=_UNSET) -> dict:
        full, rel = self._resolve(path)
        if not full.is_file():
            raise WorkspaceError("not_found", f"{path} does not exist.")
        if not old_text:
            raise WorkspaceError("bad_arguments", "old_text must not be empty.")
        self._check_expected(full, path, expected_sha256)
        raw = full.read_bytes()
        if b"\0" in raw[:BINARY_SNIFF_BYTES]:
            raise WorkspaceError("not_text", f"{path} is a binary file and can't be edited as text.")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise WorkspaceError("not_text", f"{path} isn't UTF-8 text and can't be edited safely.") from None
        if _eol(text) == "crlf":
            # The agent writes \n; a CRLF file keeps CRLF on every line it touches.
            old_text, new_text = _to_crlf(old_text), _to_crlf(new_text)
        count = text.count(old_text)
        if count == 0:
            raise WorkspaceError("no_match", f"The text to replace was not found in {path}.")
        if count > 1:
            raise WorkspaceError("ambiguous_match", f"The text to replace occurs {count} times in {path}; include more context.")
        data = text.replace(old_text, new_text, 1).encode("utf-8")
        full.write_bytes(data)
        return {"path": self._show(rel), "replaced": 1, "sha256": _sha(data)}

    def run_command(self, command: str, timeout_seconds: int = DEFAULT_COMMAND_SECONDS,
                    on_output: Optional[Callable[[str], None]] = None,
                    on_start: Optional[Callable[[subprocess.Popen], None]] = None, cwd: str = ".") -> dict:
        if not isinstance(command, str) or not command.strip():
            raise WorkspaceError("bad_arguments", "A command is required.")
        if cwd in (".", "", "./", None):
            folder = self.root
        else:
            folder, _ = self._resolve(str(cwd))
            if not folder.is_dir():
                raise WorkspaceError("not_a_folder", f"{cwd} is not a folder.")
        timeout = max(1, min(int(timeout_seconds), MAX_COMMAND_SECONDS))
        # Commands run in the workspace's own repository, never one a parent process pointed git at.
        env = {k: v for k, v in os.environ.items() if not k.startswith("NOVA_CODE_") and k not in REPO_LOCATION_VARS}
        proc = subprocess.Popen(
            command, shell=True, cwd=folder, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            # its own process group, so stopping it also stops what the shell started
            start_new_session=os.name != "nt",
        )
        if on_start:
            on_start(proc)
        chunks: list[str] = []

        def pump() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                chunks.append(line)
                if on_output:
                    on_output(line)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
        reader.join(timeout=5)
        return {"exit_code": proc.returncode, "output": _tail("".join(chunks)), "timed_out": timed_out,
                "killed": bool(getattr(proc, "_nova_killed", False))}

    # -- dispatch ----------------------------------------------------------
    OPERATIONS = ("list_dir", "read_file", "search", "write_file", "edit_file", "run_command")
    CHECKPOINT_OPERATIONS = {
        "checkpoint.save": "checkpoint_save", "checkpoint.note_after": "checkpoint_note_after",
        "checkpoint.plan": "checkpoint_plan", "checkpoint.restore": "checkpoint_restore",
        "checkpoint.drop": "checkpoint_drop",
    }
    NOVA_OPERATIONS = {
        "nova.lookup": "lookup", "nova.source": "source", "nova.store": "store", "nova.read": "read",
        "nova.search": "search", "nova.forget": "forget", "nova.note": "note",
        "nova.workspace_read": "workspace_read", "nova.workspace_write": "workspace_write",
        "nova.session_note": "session_note", "nova.list": "list",
    }
    GIT_OPERATIONS = {
        "git.status": "status", "git.file_versions": "file_versions", "git.diff": "diff",
        "git.stage": "stage", "git.unstage": "unstage", "git.commit": "commit", "git.branches": "branches",
        "git.switch": "switch", "git.create_branch": "create_branch", "git.push": "push",
        "git.remote": "remote", "git.init": "init",
    }

    # -- checkpoints: copies of files before the agent changes them ----------
    def _checkpoints(self) -> Path:
        root = self.root / CHECKPOINT_ROOT
        if not root.is_dir():
            root.mkdir(parents=True, exist_ok=True)
        ignore = root / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*")  # never committed, without touching the user's .gitignore
        return root

    def _checkpoint_dir(self, checkpoint_id: str) -> Path:
        if not isinstance(checkpoint_id, str) or not CHECKPOINT_ID.match(checkpoint_id):
            raise WorkspaceError("bad_arguments", "Invalid checkpoint id.")
        return self._checkpoints() / checkpoint_id

    def _manifest(self, folder: Path) -> dict:
        try:
            return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"created": datetime.now(timezone.utc).isoformat(), "entries": []}

    @staticmethod
    def _save_manifest(folder: Path, manifest: dict) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def checkpoint_save(self, checkpoint_id: str, path: str) -> dict:
        folder = self._checkpoint_dir(checkpoint_id)
        full, rel = self._resolve(path)
        key = rel.as_posix()
        manifest = self._manifest(folder)
        known = next((e for e in manifest["entries"] if e["path"] == key), None)
        if known is not None:
            return {"recorded": False, "existed": known["existed"]}
        entry: dict = {"path": key, "existed": full.is_file()}
        if entry["existed"]:
            if full.stat().st_size > MAX_CHECKPOINT_FILE_BYTES:
                raise WorkspaceError("too_large", f"{path} is too large to keep an undo copy of, so it can't be changed.")
            data = full.read_bytes()
            blob = str(len(manifest["entries"]))
            (folder / "files").mkdir(parents=True, exist_ok=True)
            (folder / "files" / blob).write_bytes(data)
            entry.update({"sha256": _sha(data), "blob": blob})
        manifest["entries"].append(entry)
        self._save_manifest(folder, manifest)
        return {"recorded": True, "existed": entry["existed"]}

    def checkpoint_note_after(self, checkpoint_id: str, path: str, sha256: str) -> dict:
        folder = self._checkpoint_dir(checkpoint_id)
        _, rel = self._resolve(path)
        manifest = self._manifest(folder)
        for entry in manifest["entries"]:
            if entry["path"] == rel.as_posix():
                entry["after"] = str(sha256)
        self._save_manifest(folder, manifest)
        return {}

    def _plan(self, checkpoint_ids: list) -> tuple[dict, dict]:
        """Per path, the entries across checkpoints (oldest first) and whether the user changed it."""
        if not isinstance(checkpoint_ids, list):
            raise WorkspaceError("bad_arguments", "checkpoint_ids must be a list.")
        by_path: dict[str, list[tuple[Path, dict]]] = {}
        for checkpoint_id in checkpoint_ids:
            folder = self._checkpoint_dir(checkpoint_id)
            if not (folder / "manifest.json").is_file():
                raise WorkspaceError("missing_checkpoint",
                                     "The undo copies for these turns are gone from this folder (deleted, expired, "
                                     "or a different folder is connected), so their files can't be put back.")
            for entry in self._manifest(folder)["entries"]:
                by_path.setdefault(entry["path"], []).append((folder, entry))
        changed: dict[str, bool] = {}
        for path, entries in by_path.items():
            flag = False
            for (_, earlier), (_, later) in zip(entries, entries[1:], strict=False):
                if earlier.get("after") != (later.get("sha256") if later["existed"] else None):
                    flag = True  # someone changed it between two agent turns
            full = self.root / path
            current = _sha(full.read_bytes()) if full.is_file() else None
            last = entries[-1][1]
            expected = last.get("after", last.get("sha256") if last["existed"] else None)
            changed[path] = flag or current != expected
        return by_path, changed

    def checkpoint_plan(self, checkpoint_ids: list) -> dict:
        by_path, changed = self._plan(checkpoint_ids)
        return {
            "restore": sorted(p for p, e in by_path.items() if e[0][1]["existed"]),
            "delete": sorted(p for p, e in by_path.items() if not e[0][1]["existed"]),
            "changed_since": sorted(p for p, flag in changed.items() if flag),
        }

    def checkpoint_restore(self, checkpoint_ids: list, include_changed: list | None = None) -> dict:
        by_path, changed = self._plan(checkpoint_ids)
        include = set(include_changed or [])
        result: dict = {"restored": [], "deleted": [], "skipped": [], "failed": []}
        for path in sorted(by_path):
            if changed[path] and path not in include:
                result["skipped"].append(path)
                continue
            folder, oldest = by_path[path][0]  # the state before the earliest turn wins
            full, _ = self._resolve(path)
            try:
                if oldest["existed"]:
                    full.parent.mkdir(parents=True, exist_ok=True)
                    full.write_bytes((folder / "files" / oldest["blob"]).read_bytes())
                    result["restored"].append(path)
                else:
                    if full.exists():
                        full.unlink()
                    result["deleted"].append(path)
            except OSError as exc:
                result["failed"].append({"path": path, "message": str(exc)[:300]})
        return result

    def checkpoint_drop(self, checkpoint_ids: list) -> dict:
        dropped = 0
        for checkpoint_id in checkpoint_ids or []:
            folder = self._checkpoint_dir(checkpoint_id)
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
                dropped += 1
        return {"dropped": dropped}

    def sweep_checkpoints(self, max_age: timedelta = CHECKPOINT_RETENTION) -> int:
        """Delete checkpoint folders older than max_age. Returns how many."""
        root = self.root / CHECKPOINT_ROOT
        if not root.is_dir():
            return 0
        cutoff = datetime.now(timezone.utc) - max_age
        swept = 0
        for folder in root.iterdir():
            if not folder.is_dir() or not CHECKPOINT_ID.match(folder.name):
                continue
            try:
                created = datetime.fromisoformat(self._manifest(folder)["created"])
            except (KeyError, ValueError):
                continue
            if created < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
                swept += 1
        return swept

    def execute(self, op: str, args: dict, on_output: Optional[Callable[[str], None]] = None,
                on_start: Optional[Callable[[subprocess.Popen], None]] = None) -> dict:
        args = {k: v for k, v in dict(args or {}).items() if k not in ("on_output", "on_start")}
        if op in self.NOVA_OPERATIONS:
            try:
                return getattr(NovaStore(self.root, self._resolve), self.NOVA_OPERATIONS[op])(**args)
            except NovaError as err:
                raise WorkspaceError(err.code, err.message) from None
            except TypeError as exc:
                raise WorkspaceError("bad_arguments", f"Bad arguments for {op}: {exc}") from None
        if op in self.GIT_OPERATIONS:
            if op == "git.push":
                args["on_output"] = on_output
                args["on_start"] = on_start
            try:
                # Git may stage secret files (.env, keys) and .nova notes the user chooses to commit; never .git.
                git = GitOps(self.root, lambda p: self._resolve(p, allow_secrets=True, allow_nova=True))
                return getattr(git, self.GIT_OPERATIONS[op])(**args)
            except GitError as err:
                raise WorkspaceError(err.code, err.message) from None
            except TypeError as exc:
                raise WorkspaceError("bad_arguments", f"Bad arguments for {op}: {exc}") from None
        method = self.CHECKPOINT_OPERATIONS.get(op) or (op if op in self.OPERATIONS else None)
        if method is None:
            raise WorkspaceError("unknown_operation", f"Unknown operation: {op}")
        if op == "run_command":
            args["on_output"] = on_output
            args["on_start"] = on_start
        try:
            return getattr(self, method)(**args)
        except TypeError as exc:
            raise WorkspaceError("bad_arguments", f"Bad arguments for {op}: {exc}") from None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_eol(full: Path) -> str:
    raw = full.read_bytes()
    if b"\0" in raw[:BINARY_SNIFF_BYTES]:
        return "none"
    return _eol(raw.decode("utf-8", errors="replace"))


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, getattr(signal, "SIGKILL", 9))
        except (ProcessLookupError, PermissionError):
            proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
