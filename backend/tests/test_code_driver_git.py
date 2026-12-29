import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nova.code.driver import git_ops
from nova.code.driver.workspace import Workspace, WorkspaceError

IDENTITY_COPY = ("Set your git name and email first:\ngit config --global user.name \"Your Name\"\n"
                 "git config --global user.email you@example.com")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


class GitOpsTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        empty = tmp / "gitconfig"
        empty.write_text("")
        patcher = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(empty), "GIT_CONFIG_NOSYSTEM": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in git_ops.REPO_LOCATION_VARS:  # under a git hook these point at the real repository
            os.environ.pop(key, None)
        self.tmp = tmp
        self.root = tmp / "repo"
        self.root.mkdir()
        self.ws = Workspace(self.root)

    def init_repo(self, identity=True):
        git(self.root, "init", "-q", "-b", "main")
        if identity:
            git(self.root, "config", "user.name", "Test User")
            git(self.root, "config", "user.email", "test@example.com")

    def commit_files(self, files: dict, message="init"):
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(text.encode("utf-8"))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def run_op(self, op, **args):
        return self.ws.execute(op, args)

    def refused(self, code, op, **args):
        with self.assertRaises(WorkspaceError) as caught:
            self.run_op(op, **args)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception.message

    def entry(self, status, path):
        return next(e for e in status["entries"] if e["path"] == path)

    def test_status_not_a_repo(self):
        status = self.run_op("git.status")
        self.assertFalse(status["is_repo"])
        self.assertEqual(status["entries"], [])

    def test_status_handles_spaces_unicode_renames_and_untracked_folders(self):
        self.init_repo()
        self.commit_files({"a b.txt": "one\n", "café.py": "x = 1\n", "old.py": "y = 2\n"})
        git(self.root, "mv", "old.py", "new.py")
        (self.root / "a b.txt").write_text("two\n")
        (self.root / "café.py").write_text("x = 3\n", encoding="utf-8")
        (self.root / "newdir").mkdir()
        (self.root / "newdir" / "x.py").write_text("z\n")
        status = self.run_op("git.status")
        self.assertTrue(status["is_repo"])
        self.assertEqual(status["branch"], "main")
        self.assertEqual(status["state"], "normal")
        renamed = self.entry(status, "new.py")
        self.assertEqual((renamed["orig_path"], renamed["staged"]), ("old.py", "R"))
        self.assertEqual(self.entry(status, "a b.txt")["unstaged"], "M")
        self.assertEqual(self.entry(status, "café.py")["unstaged"], "M")
        self.assertEqual(self.entry(status, "newdir/x.py")["unstaged"], "U")
        self.assertEqual(status["truncated"], 0)

    def test_status_caps_entries(self):
        self.init_repo()
        for i in range(5):
            (self.root / f"f{i}.txt").write_text("x")
        with mock.patch.object(git_ops, "MAX_STATUS_ENTRIES", 3):
            status = self.run_op("git.status")
        self.assertEqual(len(status["entries"]), 3)
        self.assertEqual(status["truncated"], 2)

    def test_stage_unstage_and_versions(self):
        self.init_repo()
        (self.root / "new.txt").write_text("fresh\n")
        self.run_op("git.stage", paths=["new.txt"])
        self.run_op("git.unstage", paths=["new.txt"])  # before the first commit
        self.assertEqual(self.entry(self.run_op("git.status"), "new.txt")["unstaged"], "U")
        self.commit_files({"a.py": "one\n"})
        (self.root / "a.py").write_bytes(b"two\n")
        self.assertEqual(self.run_op("git.file_versions", path="a.py"), {"before": "one\n", "after": "two\n"})
        self.run_op("git.stage", paths=["a.py"])
        self.assertEqual(self.entry(self.run_op("git.status"), "a.py")["staged"], "M")
        self.assertEqual(self.run_op("git.file_versions", path="a.py", staged=True),
                         {"before": "one\n", "after": "two\n"})
        self.run_op("git.unstage", paths=["a.py"])
        self.assertIsNone(self.entry(self.run_op("git.status"), "a.py")["staged"])

    def test_commit_with_paths_and_nothing_staged(self):
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        self.assertEqual(self.refused("nothing_staged", "git.commit", message="msg"), "Nothing is staged to commit.")
        (self.root / "x.py").write_text("x\n")
        done = self.run_op("git.commit", message="add x", paths=["x.py"])
        self.assertEqual(len(done["commit"]), 7)
        self.assertEqual(self.run_op("git.status")["entries"], [])
        self.assertIn("Test User", git(self.root, "log", "-1", "--format=%an"))

    def test_commit_without_identity_explains(self):
        self.init_repo(identity=False)
        (self.root / "x.py").write_text("x\n")
        with mock.patch.dict(os.environ, {"EMAIL": "", "GIT_AUTHOR_NAME": "", "GIT_AUTHOR_EMAIL": "",
                                          "GIT_COMMITTER_NAME": "", "GIT_COMMITTER_EMAIL": ""}):
            for key in ("EMAIL", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
                os.environ.pop(key, None)
            git(self.root, "config", "user.useConfigOnly", "true")
            self.assertEqual(self.refused("no_identity", "git.commit", message="m", paths=["x.py"]), IDENTITY_COPY)

    def test_create_branch_refuses_bad_names(self):
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        for name in ("-f", "a b", "x..y", "main;calc", ""):
            self.refused("bad_branch", "git.create_branch", name=name)
        self.run_op("git.create_branch", name="feature/ok")
        self.assertEqual(self.run_op("git.branches"), {"current": "feature/ok", "branches": ["feature/ok", "main"]})
        self.run_op("git.switch", branch="main")
        self.assertEqual(self.run_op("git.status")["branch"], "main")

    def test_switch_refused_by_local_changes_shows_gits_message(self):
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        git(self.root, "switch", "-q", "-c", "other")
        self.commit_files({"a.py": "other\n"}, "other")
        git(self.root, "switch", "-q", "main")
        (self.root / "a.py").write_text("local\n")
        self.assertIn("would be overwritten", self.refused("git_failed", "git.switch", branch="other"))

    def test_diff_trims(self):
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        (self.root / "a.py").write_text("two\n" * 100)
        with mock.patch.object(git_ops, "MAX_DIFF_CHARS", 100):
            result = self.run_op("git.diff")
        self.assertTrue(result["trimmed"])
        self.assertTrue(result["diff"].endswith("[diff trimmed]"))
        self.run_op("git.stage", paths=["a.py"])
        self.assertIn("+two", self.run_op("git.diff", staged=True, path="a.py")["diff"])

    def test_remote_strips_credentials(self):
        self.init_repo()
        self.assertEqual(self.run_op("git.remote")["url"], None)
        git(self.root, "remote", "add", "origin", "https://user:secret@dev.azure.com/org/proj/_git/repo")
        self.commit_files({"a.py": "one\n"})
        remote = self.run_op("git.remote")
        self.assertEqual(remote["url"], "https://dev.azure.com/org/proj/_git/repo")
        self.assertEqual(remote["default_branch"], "main")
        self.assertNotIn("secret", repr(remote))

    def test_push_sets_upstream_to_a_bare_remote(self):
        bare = self.tmp / "remote.git"
        git(self.tmp, "init", "-q", "--bare", str(bare))
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        git(self.root, "remote", "add", "origin", str(bare))
        git(self.root, "switch", "-q", "-c", "feature/x")
        chunks = []
        result = self.ws.execute("git.push", {}, on_output=chunks.append)
        self.assertEqual(result["exit_code"], 0, result["output"])
        self.assertTrue(result["set_upstream"])
        self.assertTrue("".join(chunks))
        self.assertEqual(self.run_op("git.status")["upstream"], "origin/feature/x")
        self.assertFalse(self.ws.execute("git.push", {})["set_upstream"])

    def test_git_never_prompts_in_a_terminal(self):
        calls = []
        real = subprocess.Popen

        def spy(args, **kwargs):
            calls.append((args, kwargs))
            return real(args, **kwargs)

        with mock.patch.object(git_ops.subprocess, "Popen", spy):
            self.run_op("git.status")
        args, kwargs = calls[0]
        self.assertEqual(args[:3], ["git", "-c", "core.quotepath=false"])
        self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertNotEqual(kwargs.get("shell"), True)

    def test_git_missing(self):
        with mock.patch.object(git_ops.shutil, "which", return_value=None):
            self.assertEqual(self.refused("git_missing", "git.status"), "Git isn't installed on this computer.")

    def test_path_outside_workspace_refused(self):
        self.init_repo()
        self.refused("outside_workspace", "git.stage", paths=["../x"])
        self.refused("protected_path", "git.stage", paths=[".git/config"])

    def test_init_and_unknown_op(self):
        self.run_op("git.init")
        self.assertTrue(self.run_op("git.status")["is_repo"])
        self.refused("unknown_operation", "git.nope")


    def test_secret_files_can_be_staged_but_diffs_hide_them(self):
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        (self.root / ".env").write_bytes(b"TOKEN=hunter2\n")
        (self.root / ".env.example").write_bytes(b"TOKEN=\n")
        (self.root / "a.py").write_bytes(b"two\n")
        self.run_op("git.stage", paths=[".env", ".env.example", "a.py"])
        staged = {e["path"] for e in self.run_op("git.status")["entries"] if e["staged"]}
        self.assertEqual(staged, {".env", ".env.example", "a.py"})
        diff = self.run_op("git.diff", staged=True)["diff"]
        self.assertIn("+two", diff)
        self.assertNotIn("hunter2", diff)
        self.assertNotIn("hunter2", self.run_op("git.diff", staged=True, path=".env")["diff"])
        self.refused("protected_path", "git.stage", paths=[".git/config"])  # .nova notes may be committed (slice 6)


    def test_git_ignores_repo_location_from_the_environment(self):
        # A git hook (or an IDE) exports GIT_DIR/GIT_WORK_TREE: git must still act on the workspace only.
        other = self.tmp / "other"
        other.mkdir()
        subprocess.run(["git", "init", "-q", str(other)], check=True, capture_output=True,
                       env={k: v for k, v in os.environ.items() if k not in git_ops.REPO_LOCATION_VARS})
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other),
                                          "GIT_INDEX_FILE": str(other / ".git" / "index")}):
            self.assertFalse(self.run_op("git.status")["is_repo"])
            self.run_op("git.init")
            out = self.ws.execute("run_command", {"command": "git rev-parse --show-toplevel"})["output"]
        self.assertTrue((self.root / ".git").is_dir())
        self.assertEqual(Path(out.strip()).resolve(), self.root.resolve())


    def test_paths_are_literal_never_git_patterns(self):
        # A file named like a pattern is just that file; ":(top)" can't reach a parent repository.
        parent = self.tmp / "parent"
        (parent / "ws" / "pages").mkdir(parents=True)
        git(parent, "init", "-q", "-b", "main")
        git(parent, "config", "user.name", "P")
        git(parent, "config", "user.email", "p@x.io")
        (parent / "outside.txt").write_bytes(b"old\n")
        (parent / "ws" / "pages" / "i.tsx").write_bytes(b"i\n")
        (parent / "ws" / "pages" / "[id].tsx").write_bytes(b"id\n")
        git(parent, "add", "-A")
        git(parent, "commit", "-q", "-m", "init")
        (parent / "outside.txt").write_bytes(b"SECRET-OUTSIDE\n")
        (parent / "ws" / "pages" / "i.tsx").write_bytes(b"i2\n")
        (parent / "ws" / "pages" / "[id].tsx").write_bytes(b"id2\n")
        ws = Workspace(parent / "ws")
        for path in (":(top)", ":/", "*", ":(glob)**"):
            try:
                diff = ws.execute("git.diff", {"path": path})["diff"]
            except WorkspaceError:
                continue
            self.assertNotIn("SECRET-OUTSIDE", diff, path)
        ws.execute("git.stage", {"paths": ["pages/[id].tsx"]})
        staged = {e["path"] for e in ws.execute("git.status", {})["entries"] if e["staged"]}
        self.assertEqual(staged, {"pages/[id].tsx"})

    def test_commit_with_paths_commits_only_those_paths(self):
        self.init_repo()
        self.commit_files({"a.py": "one\n", "b.py": "one\n"})
        (self.root / "a.py").write_bytes(b"two\n")
        (self.root / "b.py").write_bytes(b"two\n")
        (self.root / "new.py").write_bytes(b"new\n")
        self.run_op("git.stage", paths=["b.py"])  # the user's own staging
        self.run_op("git.commit", message="agent commit", paths=["a.py", "new.py"])
        committed = git(self.root, "show", "--name-only", "--format=", "HEAD").split()
        self.assertEqual(sorted(committed), ["a.py", "new.py"])
        self.assertEqual(self.entry(self.run_op("git.status"), "b.py")["staged"], "M")  # still staged, not committed

    def test_stage_and_unstage_all_with_a_dot(self):
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        for i in range(3):
            (self.root / f"n{i}.py").write_bytes(b"x\n")
        (self.root / "a.py").write_bytes(b"two\n")
        self.run_op("git.stage", paths=["."])
        self.assertTrue(all(e["staged"] for e in self.run_op("git.status")["entries"]))
        self.run_op("git.unstage", paths=["."])
        self.assertFalse(any(e["staged"] for e in self.run_op("git.status")["entries"]))

    def test_unstaging_a_rename_with_both_paths_clears_it(self):
        self.init_repo()
        self.commit_files({"old.py": "x\n"})
        git(self.root, "mv", "old.py", "new.py")
        self.run_op("git.unstage", paths=["new.py", "old.py"])
        self.assertFalse(any(e["staged"] for e in self.run_op("git.status")["entries"]))

    def test_push_that_hangs_is_killed_with_its_children(self):
        import sys
        import time
        self.init_repo()
        self.commit_files({"a.py": "one\n"})
        git(self.root, "remote", "add", "origin", "ssh://git@example.invalid/x.git")
        # A fake ssh that never answers: it is git's child and holds the output pipe open.
        fake_ssh = f'"{sys.executable}" -c "import time; time.sleep(60)"'
        started = []
        with mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": fake_ssh}), \
                mock.patch.object(git_ops, "PUSH_TIMEOUT_SECONDS", 2):
            t0 = time.monotonic()
            result = self.ws.execute("git.push", {}, on_start=started.append)
            elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 20)
        self.assertNotEqual(result["exit_code"], 0)
        self.assertEqual(len(started), 1)  # the page can stop it

    def test_git_gets_no_stdin(self):
        calls = []
        real = subprocess.Popen

        def spy(args, **kwargs):
            calls.append(kwargs)
            return real(args, **kwargs)

        with mock.patch.object(git_ops.subprocess, "Popen", spy):
            self.run_op("git.status")
        self.assertTrue(calls)
        self.assertTrue(all(k.get("stdin") == subprocess.DEVNULL for k in calls))


if __name__ == "__main__":
    unittest.main()
