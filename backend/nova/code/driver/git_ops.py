"""Git for the dev driver: the `git` executable with fixed argument lists, never a shell."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit, urlunsplit

MAX_STATUS_ENTRIES = 2000
MAX_DIFF_CHARS = 60_000
MAX_ERROR_CHARS = 2000
GIT_TIMEOUT_SECONDS = 60
PUSH_TIMEOUT_SECONDS = 300
DIFF_TRIMMED = "[diff trimmed]"

NOT_A_REPO = "This folder isn't a git repository"
GIT_MISSING = "Git isn't installed on this computer."
NO_IDENTITY = ("Set your git name and email first:\ngit config --global user.name \"Your Name\"\n"
               "git config --global user.email you@example.com")
NOTHING_STAGED = "Nothing is staged to commit."
BAD_BRANCH = "That isn't a valid branch name. Use letters, numbers, and . _ - / only."
SAFE_BRANCH = re.compile(r"^[A-Za-z0-9._/-]+$")
# Diffs go to the model (git_diff, generated messages): never include secret files' contents.
SECRET_EXCLUDES = tuple(f":(exclude,glob,icase)**/{pattern}" for pattern in
                        (".env*", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*"))

_STAGED = {"M": "M", "T": "M", "A": "A", "D": "D", "R": "R", "C": "A"}
_UNSTAGED = {"M": "M", "T": "M", "D": "D", "A": "M"}
# Variables that point git at another repository (git hooks and some IDEs export them).
REPO_LOCATION_VARS = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_QUARANTINE_PATH",
})
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


class GitError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOVA_CODE_") and k not in REPO_LOCATION_VARS}
    env["GIT_TERMINAL_PROMPT"] = "0"  # a credential prompt nobody can see would hang forever
    return env


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop a process and everything it started (git's ssh/https helpers keep pipes open otherwise)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=_NO_WINDOW)
    else:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


class GitOps:
    def __init__(self, root: Path, resolve: Callable[[str], tuple[Path, Path]]) -> None:
        self.root = root
        self.resolve = resolve

    # -- running git -------------------------------------------------------
    def _git(self, *args: str, check: bool = True, timeout: int = GIT_TIMEOUT_SECONDS) -> subprocess.CompletedProcess:
        if shutil.which("git") is None:
            raise GitError("git_missing", GIT_MISSING)
        proc = subprocess.Popen(["git", "-c", "core.quotepath=false", *args], cwd=self.root, env=_env(),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=_NO_WINDOW)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            proc.communicate()
            raise GitError("git_failed", f"git {args[0]} took too long and was stopped.") from None
        done = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
        if check and done.returncode != 0:
            raise self._failure(done)
        return done

    @staticmethod
    def _failure(done: subprocess.CompletedProcess) -> GitError:
        text = (_decode(done.stderr) or _decode(done.stdout)).strip()
        if "Please tell me who you are" in text or "unable to auto-detect email" in text \
                or "empty ident name" in text:
            return GitError("no_identity", NO_IDENTITY)
        return GitError("git_failed", text[:MAX_ERROR_CHARS] or "git failed.")

    def _is_repo(self) -> bool:
        done = self._git("rev-parse", "--is-inside-work-tree", check=False)
        return done.returncode == 0 and _decode(done.stdout).strip() == "true"

    def _need_repo(self) -> None:
        if not self._is_repo():
            raise GitError("not_a_repo", NOT_A_REPO)

    def _rel(self, path: str) -> str:
        """A pathspec for exactly this path: never a git pattern or magic like :(top)."""
        _, rel = self.resolve(path)
        return ":(literal)" + (rel.as_posix() or ".")

    def _paths(self, paths) -> list[str]:
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
            raise GitError("bad_arguments", "A list of paths is required.")
        return [self._rel(p) for p in paths]

    def _has_head(self) -> bool:
        return self._git("rev-parse", "--verify", "-q", "HEAD", check=False).returncode == 0

    def _current(self) -> Optional[str]:
        name = _decode(self._git("branch", "--show-current").stdout).strip()
        return name or None

    # -- status ------------------------------------------------------------
    def status(self) -> dict:
        result = {"is_repo": False, "branch": None, "upstream": None, "ahead": 0, "behind": 0,
                  "state": "normal", "entries": [], "truncated": 0}
        if not self._is_repo():
            return result
        result["is_repo"] = True
        prefix = _decode(self._git("rev-parse", "--show-prefix").stdout).strip()
        raw = self._git("status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all", "--", ".").stdout
        records = _decode(raw).split("\0")
        entries: list[dict] = []
        i = 0
        while i < len(records):
            rec = records[i]
            i += 1
            if not rec:
                continue
            if rec.startswith("# "):
                key, _, value = rec[2:].partition(" ")
                if key == "branch.head":
                    if value == "(detached)":
                        result["state"] = "detached"
                    else:
                        result["branch"] = value
                elif key == "branch.upstream":
                    result["upstream"] = value
                elif key == "branch.ab":
                    ahead, behind = value.split(" ")
                    result["ahead"], result["behind"] = int(ahead[1:]), abs(int(behind[1:]))
                continue
            kind = rec[0]
            orig = None
            if kind == "1":
                parts = rec.split(" ", 8)
                xy, path = parts[1], parts[8]
            elif kind == "2":
                parts = rec.split(" ", 9)
                xy, path = parts[1], parts[9]
                orig = records[i] if i < len(records) else None
                i += 1
            elif kind == "u":
                path = rec.split(" ", 10)[10]
                entries.append({"path": path, "orig_path": None, "staged": None, "unstaged": "C"})
                continue
            elif kind == "?":
                entries.append({"path": rec[2:], "orig_path": None, "staged": None, "unstaged": "U"})
                continue
            else:
                continue
            entries.append({"path": path, "orig_path": orig, "staged": _STAGED.get(xy[0]),
                            "unstaged": _UNSTAGED.get(xy[1])})
        if prefix:  # the workspace is a folder inside a bigger repository: show paths from the workspace
            for e in entries:
                e["path"] = e["path"][len(prefix):] if e["path"].startswith(prefix) else e["path"]
                if e["orig_path"] and e["orig_path"].startswith(prefix):
                    e["orig_path"] = e["orig_path"][len(prefix):]
        if result["state"] == "normal":
            git_dir = Path(_decode(self._git("rev-parse", "--absolute-git-dir").stdout).strip())
            if (git_dir / "MERGE_HEAD").exists():
                result["state"] = "merging"
            elif (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
                result["state"] = "rebasing"
        result["truncated"] = max(0, len(entries) - MAX_STATUS_ENTRIES)
        result["entries"] = entries[:MAX_STATUS_ENTRIES]
        return result

    # -- diffs -------------------------------------------------------------
    def _show(self, spec: str) -> str:
        done = self._git("show", spec, check=False)
        return _decode(done.stdout) if done.returncode == 0 else ""

    def file_versions(self, path: str, staged: bool = False) -> dict:
        self._need_repo()
        full, rel = self.resolve(path)
        name = "./" + rel.as_posix()
        index = self._show(":" + name)
        if staged:
            return {"before": self._show("HEAD:" + name) if self._has_head() else "", "after": index}
        after = _decode(full.read_bytes()) if full.is_file() else ""
        return {"before": index, "after": after}

    def diff(self, path: Optional[str] = None, staged: bool = False) -> dict:
        self._need_repo()
        args = ["diff", "--no-color", "--no-ext-diff"]
        if staged:
            args.append("--cached")
        args += ["--", self._rel(path) if path else ".", *SECRET_EXCLUDES]
        text = _decode(self._git(*args).stdout)
        if len(text) > MAX_DIFF_CHARS:
            return {"diff": text[:MAX_DIFF_CHARS] + "\n" + DIFF_TRIMMED, "trimmed": True}
        return {"diff": text, "trimmed": False}

    # -- staging and committing -------------------------------------------
    def stage(self, paths: list) -> dict:
        self._need_repo()
        self._git("add", "-A", "--", *self._paths(paths))
        return {}

    def unstage(self, paths: list) -> dict:
        self._need_repo()
        rels = self._paths(paths)
        if self._has_head():
            self._git("restore", "--staged", "--", *rels)
        else:
            self._git("rm", "-q", "--cached", "-r", "--", *rels)
        return {}

    def commit(self, message: str, paths: Optional[list] = None) -> dict:
        self._need_repo()
        if not isinstance(message, str) or not message.strip():
            raise GitError("bad_arguments", "A commit message is required.")
        only: list[str] = []
        if paths:  # commit exactly these (as the approval card shows); anything else staged stays staged
            only = self._paths(paths)
            self._git("add", "-A", "--", *only)
        if self._git("diff", "--cached", "--quiet", "--", *only, check=False).returncode == 0:
            raise GitError("nothing_staged", NOTHING_STAGED)
        self._git("commit", "-q", "-m", message.strip(), *(["--", *only] if only else []))
        sha = _decode(self._git("rev-parse", "--short=7", "HEAD").stdout).strip()
        return {"commit": sha, "summary": message.strip().splitlines()[0]}

    # -- branches ----------------------------------------------------------
    def _branch_name(self, name) -> str:
        if not isinstance(name, str) or not name or name.startswith("-") or not SAFE_BRANCH.match(name):
            raise GitError("bad_branch", BAD_BRANCH)
        if self._git("check-ref-format", "--branch", name, check=False).returncode != 0:
            raise GitError("bad_branch", BAD_BRANCH)
        return name

    def branches(self) -> dict:
        self._need_repo()
        names = _decode(self._git("for-each-ref", "--format=%(refname:short)", "refs/heads").stdout).split()
        return {"current": self._current(), "branches": sorted(names)}

    def switch(self, branch: str) -> dict:
        self._need_repo()
        self._git("switch", "-q", self._branch_name(branch))
        return {}

    def create_branch(self, name: str) -> dict:
        self._need_repo()
        self._git("switch", "-q", "-c", self._branch_name(name))
        return {}

    # -- remote ------------------------------------------------------------
    def remote(self) -> dict:
        self._need_repo()
        done = self._git("remote", "get-url", "origin", check=False)
        url = _decode(done.stdout).strip() if done.returncode == 0 else None
        if url:
            parts = urlsplit(url)
            if parts.scheme in ("http", "https") and "@" in parts.netloc:
                url = urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]))
        default = None
        head = self._git("symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False)
        if head.returncode == 0:
            default = _decode(head.stdout).strip().removeprefix("origin/") or None
        if default is None:
            local = set(_decode(self._git("for-each-ref", "--format=%(refname:short)", "refs/heads").stdout).split())
            default = next((b for b in ("main", "master") if b in local), None)
        return {"url": url, "default_branch": default}

    def _push_env(self) -> dict:
        env = _env()
        has_ssh_command = self._git("config", "--get", "core.sshCommand", check=False).returncode == 0
        if not (env.get("GIT_SSH_COMMAND") or env.get("GIT_SSH") or has_ssh_command):
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"  # no hidden host-key or passphrase prompt
        return env

    def push(self, on_output: Optional[Callable[[str], None]] = None,
             on_start: Optional[Callable[[subprocess.Popen], None]] = None) -> dict:
        self._need_repo()
        branch = self._current()
        if branch is None:
            raise GitError("git_failed", "Switch to a branch before pushing.")
        has_upstream = self._git("rev-parse", "--abbrev-ref", "@{u}", check=False).returncode == 0
        args = ["push"] if has_upstream else ["push", "-u", "origin", branch]
        proc = subprocess.Popen(["git", "-c", "core.quotepath=false", *args], cwd=self.root, env=self._push_env(),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=_NO_WINDOW)
        if on_start:
            on_start(proc)  # lets the page stop it
        timer = threading.Timer(PUSH_TIMEOUT_SECONDS, kill_tree, args=(proc,))
        timer.start()
        chunks: list[str] = []
        try:
            for line in iter(proc.stdout.readline, b""):
                text = _decode(line)
                chunks.append(text)
                if on_output:
                    on_output(text)
            proc.wait()
        finally:
            timer.cancel()
        return {"exit_code": proc.returncode, "output": "".join(chunks)[-MAX_ERROR_CHARS * 4:],
                "set_upstream": not has_upstream}

    def init(self) -> dict:
        self._git("init", "-q")
        return {}
