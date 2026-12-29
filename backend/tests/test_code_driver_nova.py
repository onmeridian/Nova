import base64
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nova.code.driver import nova_store
from nova.code.driver.git_ops import REPO_LOCATION_VARS
from nova.code.driver.workspace import Workspace, WorkspaceError
from nova.code.novafile.format import Digest, DigestChunk, render

NOT_A_DOCUMENT = "Use read_file for this file; .nova digests documents (PDF, Word, PowerPoint, Excel, CSV, HTML)."


def digest_for(data: bytes, source: str = "docs/a.pdf") -> str:
    sha = hashlib.sha256(data).hexdigest()
    return render(Digest(
        header={"kind": "digest", "source": source, "sha256": sha, "source_tokens": 900, "digest_tokens": 40,
                "chunks": 2, "created": "2026-12-24T00:00:00Z"},
        summary="Tax policy.", outline=["4.2 Rounding .... p11 [c2]"], facts=["- rounding: half-up [c2 p11]"],
        chunks=[DigestChunk("c1", 1, "Intro", 20, "This guide explains invoices."),
                DigestChunk("c2", 11, "4.2 Rounding", 30, "Amounts are rounded half-up to 2 decimals.")],
    ))


class NovaStoreBase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "docs").mkdir()
        self.pdf = b"%PDF-1.4 fake document bytes"
        (self.root / "docs" / "a.pdf").write_bytes(self.pdf)
        self.sha = hashlib.sha256(self.pdf).hexdigest()
        self.ws = Workspace(self.root)

    def run_op(self, op, **args):
        return self.ws.execute(op, args)

    def error(self, op, **args):
        with self.assertRaises(WorkspaceError) as ctx:
            self.run_op(op, **args)
        return ctx.exception

    def store(self, data=None, source="docs/a.pdf"):
        data = self.pdf if data is None else data
        return self.run_op("nova.store", sha256=hashlib.sha256(data).hexdigest(), text=digest_for(data, source))



class NovaStoreTests(NovaStoreBase):
    def test_lookup_hashes_content_and_reports_hits(self):
        found = self.run_op("nova.lookup", path="docs/a.pdf")
        self.assertEqual(found["sha256"], self.sha)
        self.assertEqual(found["bytes"], len(self.pdf))
        self.assertFalse(found["digested"])
        self.store()
        self.assertTrue(self.run_op("nova.lookup", path="docs/a.pdf")["digested"])
        (self.root / "b").mkdir()
        (self.root / "b" / "copy.pdf").write_bytes(self.pdf)
        self.assertTrue(self.run_op("nova.lookup", path="b/copy.pdf")["digested"])

    def test_lookup_refuses_code_ignored_secret_and_huge_files(self):
        (self.root / "a.py").write_text("x = 1\n")
        err = self.error("nova.lookup", path="a.py")
        self.assertEqual((err.code, err.message), ("not_a_document", NOT_A_DOCUMENT))
        (self.root / ".novaignore").write_text("private/\n")
        (self.root / "private").mkdir()
        (self.root / "private" / "x.pdf").write_bytes(b"%PDF")
        err = self.error("nova.lookup", path="private/x.pdf")
        self.assertEqual((err.code, err.message), ("novaignored", "This file is excluded by .novaignore"))
        (self.root / ".env.pdf").write_bytes(b"%PDF")
        self.assertEqual(self.error("nova.lookup", path=".env.pdf").code, "protected_path")
        (self.root / "big.pdf").write_bytes(b"x" * 11)
        with mock.patch.object(nova_store, "MAX_DOCUMENT_BYTES", 10):
            self.assertEqual(self.error("nova.lookup", path="big.pdf").code, "too_large")

    def test_source_comes_in_pieces(self):
        (self.root / "ten.pdf").write_bytes(b"0123456789")
        pieces, offset = [], 0
        with mock.patch.object(nova_store, "SOURCE_PIECE_BYTES", 4):
            while offset is not None:
                part = self.run_op("nova.source", path="ten.pdf", offset=offset)
                pieces.append(base64.b64decode(part["data"]))
                offset = part["next_offset"]
                self.assertEqual(part["sha256"], hashlib.sha256(b"0123456789").hexdigest())
        self.assertEqual(pieces, [b"0123", b"4567", b"89"])

    def test_store_in_parts_writes_once_and_checks_the_hash(self):
        text = digest_for(self.pdf)
        half = len(text) // 2
        self.run_op("nova.store", sha256=self.sha, text=text[:half], part=0, final=False)
        self.run_op("nova.store", sha256=self.sha, text=text[half:], part=1, final=True)
        files = list((self.root / ".nova" / "files").rglob("*"))
        self.assertEqual([p for p in files if p.is_file()],
                         [self.root / ".nova" / "files" / self.sha[:2] / f"{self.sha}.nova"])
        self.assertEqual(self.error("nova.store", sha256="0" * 64, text=text).code, "bad_digest")
        self.assertEqual(self.error("nova.store", sha256=self.sha, text="hello").code, "bad_digest")
        self.assertIn("index.db", (self.root / ".nova" / ".gitignore").read_text())

    def test_read_summary_and_chunks(self):
        self.store()
        summary = self.run_op("nova.read", sha256=self.sha)
        self.assertIn("## summary", summary["text"])
        self.assertNotIn("## chunks", summary["text"])
        self.assertEqual(summary["source"], "docs/a.pdf")
        self.assertEqual(summary["source_tokens"], 900)
        chunks = self.run_op("nova.read", sha256=self.sha, level="chunks", chunks=["c2", "c9"])
        self.assertIn("rounded half-up", chunks["text"])
        self.assertNotIn("explains invoices", chunks["text"])
        self.assertEqual(chunks["missing"], ["c9"])
        self.assertEqual(self.error("nova.read", sha256=self.sha, level="chunks",
                                    chunks=[f"c{i}" for i in range(9)]).code, "bad_arguments")
        self.assertEqual(self.error("nova.read", sha256="1" * 64).code, "not_digested")

    def test_search_finds_chunks_and_rebuilds_a_lost_index(self):
        self.store()
        hits = self.run_op("nova.search", query="rounding")["results"]
        self.assertEqual([h["chunk"] for h in hits], ["c2"])
        self.assertEqual(hits[0]["source"], "docs/a.pdf")
        self.assertEqual(hits[0]["page"], 11)
        (self.root / ".nova" / "index.db").unlink()
        self.assertEqual([h["chunk"] for h in self.run_op("nova.search", query="ROUNDED")["results"]], ["c2"])

    def test_search_survives_fts_syntax(self):
        self.store()
        for query in ('"', "*", "AND", "-x", "a:b", "NEAR(", "", "rounded*"):
            with self.subTest(query=query):
                self.assertIsInstance(self.run_op("nova.search", query=query)["results"], list)

    def test_forget_removes_digest_and_index_rows(self):
        self.store()
        self.assertTrue(self.run_op("nova.forget", sha256=self.sha)["removed"])
        self.assertFalse(self.run_op("nova.lookup", path="docs/a.pdf")["digested"])
        self.assertEqual(self.run_op("nova.search", query="rounding")["results"], [])

    def test_notes_scratchbook_and_session_notes(self):
        first = self.run_op("nova.workspace_read")
        self.assertFalse(first["exists"])
        self.assertIn("## commands", first["text"])
        self.run_op("nova.note", kind="command", text="run\npytest -q")
        text = self.run_op("nova.workspace_read")["text"]
        self.assertLess(text.index("## commands"), text.index("- run pytest -q"))
        self.assertEqual(self.error("nova.note", kind="rumour", text="x").code, "bad_arguments")
        self.assertEqual(self.error("nova.workspace_write", text="x" * 64_001).code, "too_large")
        self.run_op("nova.workspace_write", text="## decisions\n- key AKIAABCDEFGHIJKLMNOP\n")
        saved = self.run_op("nova.workspace_read")
        self.assertTrue(saved["exists"])
        self.assertIn("[redacted]", saved["text"])
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", saved["text"])
        self.assertEqual(self.error("nova.session_note", session_id="../x", line="hi").code, "bad_arguments")
        self.run_op("nova.session_note", session_id="cs_1", line="09:30 asked: hello\nthere")
        listing = self.run_op("nova.list")
        self.assertEqual(listing["session_notes"], ["09:30 asked: hello there"])
        self.assertTrue(listing["workspace_exists"])

    def test_list_shows_digests_with_their_savings(self):
        self.store()
        digests = self.run_op("nova.list")["digests"]
        self.assertEqual(len(digests), 1)
        self.assertEqual({k: digests[0][k] for k in ("source", "sha256", "source_tokens", "digest_tokens")},
                         {"source": "docs/a.pdf", "sha256": self.sha, "source_tokens": 900, "digest_tokens": 40})

    def test_agent_file_tools_still_cannot_touch_dot_nova(self):
        self.run_op("nova.note", kind="todo", text="x")
        self.assertEqual(self.error("read_file", path=".nova/workspace.nova").code, "protected_path")


class NovaGitTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in REPO_LOCATION_VARS:
            os.environ.pop(name, None)
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        empty = self.root.parent / f"{self.root.name}-gitconfig"
        empty.write_text("")
        self.addCleanup(empty.unlink)
        os.environ["GIT_CONFIG_GLOBAL"] = str(empty)
        os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.root, check=True)
        self.ws = Workspace(self.root)

    def test_git_can_stage_dot_nova_files(self):
        self.ws.execute("nova.note", {"kind": "todo", "text": "write docs"})
        self.ws.execute("nova.search", {"query": "x"})  # makes index.db
        self.ws.execute("git.stage", {"paths": [".nova/workspace.nova"]})
        entries = {e["path"]: e for e in self.ws.execute("git.status", {})["entries"]}
        self.assertTrue(entries[".nova/workspace.nova"]["staged"])
        self.assertFalse(any("index.db" in p for p in entries))
        with self.assertRaises(WorkspaceError):
            self.ws.execute("git.stage", {"paths": [".git/config"]})


class NovaHardeningTests(NovaStoreBase):
    def junction(self, link: Path, target: Path) -> None:
        target.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
            if done.returncode:
                self.skipTest("can't make a junction here")
        else:
            os.symlink(target, link)

    def test_links_inside_dot_nova_are_refused(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (self.root / ".nova").mkdir()
        self.junction(self.root / ".nova" / "sessions", outside / "sessions")
        with self.assertRaises(WorkspaceError) as ctx:
            self.run_op("nova.session_note", session_id="cs_1", line="hello")
        self.assertEqual(ctx.exception.code, "protected_path")
        self.assertEqual(list((outside / "sessions").iterdir()), [])

    def test_a_linked_dot_nova_folder_is_refused(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "nova").mkdir()
        (outside / "nova" / "workspace.nova").write_text("SECRET-FROM-OUTSIDE")
        self.junction(self.root / ".nova", outside / "nova")
        for op, args in (("nova.workspace_read", {}), ("nova.note", {"kind": "todo", "text": "x"}),
                         ("nova.list", {}), ("nova.search", {"query": "x"})):
            with self.subTest(op=op), self.assertRaises(WorkspaceError) as ctx:
                self.run_op(op, **args)
            self.assertEqual(ctx.exception.code, "protected_path")
        self.assertEqual((outside / "nova" / "workspace.nova").read_text(), "SECRET-FROM-OUTSIDE")

    def test_crafted_committed_digests_are_skipped_not_fatal(self):
        self.store()
        bad = self.root / ".nova" / "files" / "aa"
        bad.mkdir(parents=True)
        (bad / ("a" * 64 + ".nova")).write_text('%NOVA 1\n{"kind":"digest","sha256":["x"],"source":5}\n## chunks\n[c1 3t]\nhi\n')
        (bad / ("b" * 64 + ".nova")).write_text('%NOVA 1\n["not", "an", "object"]\n')
        (self.root / ".nova" / "index.db").unlink()
        self.assertEqual([h["chunk"] for h in self.run_op("nova.search", query="rounding")["results"]], ["c2"])
        sources = [d["source"] for d in self.run_op("nova.list")["digests"]]
        self.assertIn("docs/a.pdf", sources)

    def test_a_digest_under_the_wrong_name_or_with_secrets_is_not_trusted(self):
        text = digest_for(self.pdf).replace("Tax policy.", "Tax policy. key AKIAABCDEFGHIJKLMNOP")
        other = "c" * 64
        folder = self.root / ".nova" / "files" / other[:2]
        folder.mkdir(parents=True)
        (folder / f"{other}.nova").write_bytes(text.encode())  # header says self.sha
        self.assertEqual(self.error("nova.read", sha256=other).code, "bad_digest")
        mine = self.root / ".nova" / "files" / self.sha[:2]
        mine.mkdir(parents=True)
        (mine / f"{self.sha}.nova").write_bytes(text.encode())  # committed by hand, never redacted
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", self.run_op("nova.read", sha256=self.sha)["text"])

    def test_store_refuses_pieces_over_the_byte_limit(self):
        with mock.patch.object(nova_store, "STORE_PIECE_BYTES", 1000):
            self.assertEqual(self.error("nova.store", sha256=self.sha, text="税" * 400, final=False).code, "too_large")

    def test_scratchbook_reads_are_redacted(self):
        (self.root / ".nova").mkdir()
        (self.root / ".nova" / "workspace.nova").write_text("## decisions\n- key AKIAABCDEFGHIJKLMNOP\n")
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", self.run_op("nova.workspace_read")["text"])


if __name__ == "__main__":
    unittest.main()
