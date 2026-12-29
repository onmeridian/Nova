import os
import sys
import tempfile
import unittest
from pathlib import Path

from nova.code.driver.workspace import Workspace, WorkspaceError

PY = f'"{sys.executable}"'


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "repo"
        self.root.mkdir()
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_bytes(b"line one\nline two\nline three\n")
        (self.root / ".env").write_text("SECRET=1", encoding="utf-8")
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text("x", encoding="utf-8")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "lib.js").write_text("line two", encoding="utf-8")
        self.ws = Workspace(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def assertRefused(self, code, fn, *args, **kwargs):
        with self.assertRaises(WorkspaceError) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.code, code)

    def test_paths_outside_the_folder_are_refused(self):
        outside = Path(self._tmp.name) / "outside.txt"
        outside.write_text("no", encoding="utf-8")
        self.assertRefused("outside_workspace", self.ws.read_file, "../outside.txt")
        self.assertRefused("outside_workspace", self.ws.read_file, str(outside))
        self.assertRefused("outside_workspace", self.ws.write_file, "..\\..\\evil.txt", "x")

    def test_symlinks_out_of_the_folder_are_refused(self):
        target = Path(self._tmp.name) / "secret_dir"
        target.mkdir()
        (target / "f.txt").write_text("no", encoding="utf-8")
        try:
            os.symlink(target, self.root / "link", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks need extra rights on this machine")
        self.assertRefused("outside_workspace", self.ws.read_file, "link/f.txt")

    def test_secret_and_git_paths_are_protected(self):
        self.assertRefused("protected_path", self.ws.read_file, ".env")
        self.assertRefused("protected_path", self.ws.write_file, ".env.local", "x")
        self.assertRefused("protected_path", self.ws.read_file, "certs/server.key")
        self.assertRefused("protected_path", self.ws.write_file, ".git/config", "x")

    def test_list_dir_skips_noise_and_secrets(self):
        names = [e["path"] for e in self.ws.list_dir(".")["entries"]]
        self.assertIn("src/", names)
        self.assertIn("src/app.py", names)
        self.assertNotIn(".git/", names)
        self.assertNotIn("node_modules/", names)
        self.assertNotIn(".env", names)

    def test_read_file_whole_and_by_lines(self):
        self.assertEqual(self.ws.read_file("src/app.py")["content"], "line one\nline two\nline three\n")
        part = self.ws.read_file("src/app.py", start_line=2, end_line=2)
        self.assertEqual(part["content"], "line two\n")
        self.assertEqual(part["total_lines"], 3)

    def test_search_finds_matches_and_skips_vendored_folders(self):
        matches = self.ws.search("line t")["matches"]
        self.assertEqual([(m["path"], m["line"]) for m in matches], [("src/app.py", 2), ("src/app.py", 3)])

    def test_write_creates_folders(self):
        self.ws.write_file("pkg/new.py", "print(1)\n")
        self.assertEqual((self.root / "pkg" / "new.py").read_text(encoding="utf-8"), "print(1)\n")

    def test_edit_needs_exactly_one_match(self):
        self.ws.edit_file("src/app.py", "line two", "LINE 2")
        self.assertIn("LINE 2", (self.root / "src" / "app.py").read_text(encoding="utf-8"))
        self.assertRefused("no_match", self.ws.edit_file, "src/app.py", "missing", "x")
        self.assertRefused("ambiguous_match", self.ws.edit_file, "src/app.py", "line", "x")

    def test_run_command_returns_output_and_exit_code(self):
        lines = []
        result = self.ws.run_command(f'{PY} -c "print(42)"', on_output=lines.append)
        self.assertEqual(result["exit_code"], 0)
        self.assertIn("42", result["output"])
        self.assertTrue(any("42" in chunk for chunk in lines))
        self.assertFalse(result["timed_out"])

    def test_run_command_times_out(self):
        result = self.ws.run_command(f'{PY} -c "import time; time.sleep(30)"', timeout_seconds=1)
        self.assertTrue(result["timed_out"])

    def test_execute_dispatches_and_refuses_unknown_ops(self):
        self.assertEqual(self.ws.execute("read_file", {"path": "src/app.py", "end_line": 1})["content"], "line one\n")
        self.assertRefused("unknown_operation", self.ws.execute, "delete_everything", {})
        self.assertRefused("bad_arguments", self.ws.execute, "read_file", {"nope": 1})


    def test_protected_names_ignore_case_and_depth(self):
        self.assertRefused("protected_path", self.ws.write_file, ".ENV", "x")
        self.assertRefused("protected_path", self.ws.read_file, ".envrc")
        self.assertRefused("protected_path", self.ws.write_file, "sub/.git/config", "x")
        self.assertRefused("protected_path", self.ws.write_file, "Sub/.GIT/hooks/pre-commit", "x")
        self.assertRefused("protected_path", self.ws.write_file, "certs/SERVER.KEY", "x")

    def test_search_and_list_do_not_follow_links_out_of_the_folder(self):
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("OUTSIDE_SECRET", encoding="utf-8")
        link = self.root / "jn"
        if os.name == "nt":
            import subprocess
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
            if made.returncode != 0:
                self.skipTest("could not create a junction")
        else:
            os.symlink(outside, link, target_is_directory=True)
        self.assertEqual(self.ws.search("OUTSIDE_SECRET")["matches"], [])
        self.assertFalse(any(e["path"].startswith("jn") for e in self.ws.list_dir(".", depth=3)["entries"]))
        self.assertRefused("outside_workspace", self.ws.read_file, "jn/secret.txt")

    def test_search_does_not_read_protected_files_inside_the_folder(self):
        (self.root / "sub").mkdir()
        (self.root / "sub" / ".env.local").write_text("TOKEN=line two", encoding="utf-8")
        paths = {m["path"] for m in self.ws.search("TOKEN")["matches"]}
        self.assertEqual(paths, set())

    def test_running_commands_can_be_killed(self):
        import threading
        import time
        started = threading.Event()
        procs = []

        def on_start(proc):
            procs.append(proc)
            started.set()

        out = {}
        t = threading.Thread(target=lambda: out.update(self.ws.run_command(
            f'{PY} -c "import time; time.sleep(30)"', on_start=on_start)))
        begin = time.monotonic()
        t.start()
        self.assertTrue(started.wait(10))
        self.ws.kill(procs[0])
        t.join(20)
        self.assertLess(time.monotonic() - begin, 15)
        self.assertTrue(out["killed"])


    # ---------- slice 3: exact reads, safe writes, cwd ----------
    def test_round_trip_keeps_crlf_and_bytes(self):
        raw = b"a = 1\r\nb = 2\r\n"
        (self.root / "w.py").write_bytes(raw)
        got = self.ws.read_file("w.py")
        self.assertEqual((got["content"], got["eol"]), ("a = 1\r\nb = 2\r\n", "crlf"))
        self.ws.write_file("w.py", got["content"].replace("2", "3"), expected_sha256=got["sha256"])
        self.assertEqual((self.root / "w.py").read_bytes(), b"a = 1\r\nb = 3\r\n")

    def test_edits_to_a_crlf_file_keep_its_line_endings(self):
        (self.root / "c.py").write_bytes(b"def a():\r\n    return 1\r\n")
        self.ws.edit_file("c.py", "    return 1\n", "    return 1\n\ndef b():\n    return 2\n")
        self.assertEqual((self.root / "c.py").read_bytes(),
                         b"def a():\r\n    return 1\r\n\r\ndef b():\r\n    return 2\r\n")
        self.assertEqual(self.ws.read_file("c.py")["eol"], "crlf")

    def test_lf_and_mixed_files_are_edited_as_given(self):
        (self.root / "l.py").write_bytes(b"x = 1\n")
        self.ws.edit_file("l.py", "x = 1", "x = 1\ny = 2")
        self.assertEqual((self.root / "l.py").read_bytes(), b"x = 1\ny = 2\n")
        (self.root / "m.py").write_bytes(b"a\r\nb\n")
        self.ws.edit_file("m.py", "b\n", "b\nc\n")
        self.assertEqual((self.root / "m.py").read_bytes(), b"a\r\nb\nc\n")

    def test_writing_lf_text_over_a_crlf_file_keeps_crlf(self):
        (self.root / "w.py").write_bytes(b"a = 1\r\n")
        self.ws.write_file("w.py", "a = 2\nb = 3\n")
        self.assertEqual((self.root / "w.py").read_bytes(), b"a = 2\r\nb = 3\r\n")
        self.ws.write_file("n.py", "new\n")  # a new file is written as given
        self.assertEqual((self.root / "n.py").read_bytes(), b"new\n")

    def test_binary_and_non_utf8_files_are_flagged(self):
        (self.root / "b.bin").write_bytes(b"\x00\x01\x02")
        (self.root / "l.txt").write_bytes("café".encode("latin-1"))
        got = self.ws.read_file("b.bin")
        self.assertEqual((got["binary"], got["content"]), (True, ""))
        self.assertEqual(self.ws.read_file("l.txt")["utf8"], False)
        self.assertRefused("not_text", self.ws.edit_file, "b.bin", "a", "b")

    def test_writes_check_the_expected_hash(self):
        (self.root / "f.txt").write_text("one", encoding="utf-8")
        sha = self.ws.read_file("f.txt")["sha256"]
        (self.root / "f.txt").write_text("two", encoding="utf-8")  # changed elsewhere
        self.assertRefused("changed_on_disk", self.ws.write_file, "f.txt", "mine", expected_sha256=sha)
        self.assertRefused("changed_on_disk", self.ws.edit_file, "f.txt", "two", "x", expected_sha256=sha)
        self.assertEqual((self.root / "f.txt").read_text(encoding="utf-8"), "two")
        self.assertRefused("changed_on_disk", self.ws.write_file, "f.txt", "new", expected_sha256="")
        self.ws.write_file("g.txt", "new", expected_sha256="")  # must-not-exist passes
        self.ws.write_file("f.txt", "forced")  # no key: no check
        self.assertEqual((self.root / "f.txt").read_text(encoding="utf-8"), "forced")

    def test_cwd_must_stay_inside(self):
        (self.root / "sub").mkdir()
        out = self.ws.run_command(f'{PY} -c "import os; print(os.getcwd())"', cwd="sub")
        self.assertTrue(out["output"].strip().endswith("sub"))
        self.assertRefused("outside_workspace", self.ws.run_command, "echo hi", cwd="..")
        self.assertRefused("not_a_folder", self.ws.run_command, "echo hi", cwd="nope")


if __name__ == "__main__":
    unittest.main()
