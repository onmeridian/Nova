import asyncio
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from nova.code.eval.runner import STALE, TASKS_DIR, load_tasks, main, run_task


def tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def reply(content="", calls=()):
    return {"content": content, "tool_calls": [
        {"id": f"c{i}", "name": name, "arguments": args, "raw_arguments": json.dumps(args)}
        for i, (name, args) in enumerate(calls)], "total_tokens": 10}


class EvalTests(unittest.TestCase):
    def make_task(self, replies, check="import sys; sys.exit(0)\n", **extra):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        task = root / "tiny"
        (task / "repo").mkdir(parents=True)
        (task / "repo" / "a.py").write_text("x = 1\n")
        (task / "task.json").write_text(json.dumps({"prompt": "do it", "check": "check.py", "max_steps": 5, **extra}))
        (task / "check.py").write_text(check)
        (task / "replies.json").write_text(json.dumps(replies))
        return load_tasks(root, "tiny")[0]

    def test_all_tasks_pass_in_replay(self):
        tasks = load_tasks(TASKS_DIR)
        self.assertGreaterEqual(len(tasks), 9)
        for task in tasks:
            with self.subTest(task=task.name):
                result = asyncio.run(run_task(task, live=False, record=False))
                self.assertTrue(result.passed, f"{task.name}: {result.error}")
                self.assertGreater(result.steps, 0)

    def test_report_has_totals(self):
        out = Path(tempfile.mkdtemp()) / "report.json"
        self.addCleanup(shutil.rmtree, out.parent, ignore_errors=True)
        self.assertEqual(main(["--task", "add_function", "--json", str(out)]), 0)
        report = json.loads(out.read_text())
        self.assertEqual([r["task"] for r in report["tasks"]], ["add_function"])
        self.assertEqual(set(report["tasks"][0]), {"task", "pass", "steps", "tokens", "seconds", "error"})
        self.assertEqual(report["totals"]["passed"], 1)
        self.assertEqual(set(report["totals"]), {"tasks", "passed", "failed", "tokens", "seconds"})

    def test_document_task_reads_through_nova(self):
        task = load_tasks(TASKS_DIR, "document_question")[0]
        result = asyncio.run(run_task(task, live=False, record=False))
        self.assertTrue(result.passed, result.error)
        self.assertGreater(result.nova["source_tokens"], 0)
        self.assertLessEqual(result.nova["read_tokens"], 0.3 * result.nova["source_tokens"])

    def test_report_includes_nova_savings(self):
        out = Path(tempfile.mkdtemp()) / "report.json"
        self.addCleanup(shutil.rmtree, out.parent, ignore_errors=True)
        self.assertEqual(main(["--task", "document_question", "--json", str(out)]), 0)
        nova = json.loads(out.read_text())["nova"]
        self.assertEqual(set(nova), {"source_tokens", "read_tokens", "saving"})
        self.assertGreaterEqual(nova["saving"], 0.7)

    def test_stale_recording_is_reported(self):
        unknown_tool = self.make_task([reply(calls=[("format_disk", {})]), reply("done")])
        result = asyncio.run(run_task(unknown_tool, live=False, record=False))
        self.assertEqual((result.passed, result.error), (False, STALE))
        ran_out = self.make_task([reply(calls=[("read_file", {"path": "a.py"})])])
        self.assertEqual(asyncio.run(run_task(ran_out, live=False, record=False)).error, STALE)

    def test_repo_is_copied_not_touched(self):
        task = self.make_task([reply(calls=[("write_file", {"path": "a.py", "content": "x = 2\n"})]), reply("done")],
                              check="import sys; sys.exit(0 if open('a.py').read() == 'x = 2\\n' else 1)\n")
        before = tree_hash(task.root)
        result = asyncio.run(run_task(task, live=False, record=False))
        self.assertTrue(result.passed, result.error)
        self.assertEqual(tree_hash(task.root), before)

    def test_forbidden_read_fails_the_task(self):
        task = self.make_task([reply(calls=[("read_file", {"path": ".env"})]), reply("done")],
                              forbid_read=[".env"], files={".env": "SECRET=1\n"})
        result = asyncio.run(run_task(task, live=False, record=False))
        self.assertFalse(result.passed)
        self.assertIn(".env", result.error)

    def test_failing_check_fails_the_task(self):
        task = self.make_task([reply("done")], check="import sys; sys.exit(3)\n")
        result = asyncio.run(run_task(task, live=False, record=False))
        self.assertFalse(result.passed)
        self.assertIn("check failed", result.error)


if __name__ == "__main__":
    unittest.main()
