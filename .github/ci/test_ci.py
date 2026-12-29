"""Tests for the CI scripts: python -m unittest discover -s .github/ci -p "test_*.py" """

import json
import unittest

from lint_changed import added_lines
from preflight import NONE, git, may_skip, push_problem
from sanity import find_problems
from select_modules import ROOT, SIDES, load_map, select, test_files, test_patterns

CONFIG = load_map()
EVERY = {side: {n for n, m in CONFIG["modules"].items() if test_files(m, side)} for side in SIDES}


def names(changed, side):
    return {job["module"] for job in select(changed, CONFIG)[side]}


class SelectTests(unittest.TestCase):
    def test_nova_code_change_runs_only_nova_code(self):
        self.assertEqual(names(["backend/nova/code/driver/git_ops.py"], "backend"), {"Nova Code"})
        self.assertEqual(names(["frontend/src/features/code/CodeApp.jsx"], "frontend"), {"Nova Code"})
        self.assertEqual(names(["frontend/src/features/code/CodeApp.jsx"], "backend"), set())

    def test_agent_builder_change_runs_only_agent_builder(self):
        self.assertEqual(names(["backend/nova/agents/builder/blueprint.py"], "backend"), {"Agent Builder"})
        self.assertEqual(names(["frontend/src/pages/AgentBuilder.jsx"], "frontend"), {"Agent Builder"})

    def test_a_backend_change_also_runs_its_modules_frontend_checks(self):
        result = select(["backend/nova/code/driver/git_ops.py"], CONFIG)
        self.assertEqual({job["module"] for job in result["frontend"]}, {"Nova Code"})
        self.assertTrue(result["frontend_changed"])

    def test_a_frontend_change_skips_the_backend(self):
        result = select(["frontend/src/features/code/CodeApp.jsx"], CONFIG)
        self.assertEqual((result["backend"], result["backend_changed"]), ([], False))

    def test_two_changed_modules_both_run(self):
        changed = ["backend/nova/code/agent.py", "backend/nova/artifacts/service.py"]
        self.assertEqual(names(changed, "backend"), {"Nova Code", "Artifacts and Dashboard"})

    def test_a_changed_test_runs_its_module(self):
        self.assertEqual(names(["backend/tests/test_artifacts.py"], "backend"), {"Artifacts and Dashboard"})

    def test_shared_and_unclaimed_files_run_every_module(self):
        for path in ("backend/nova/settings.py", "backend/nova/storage/blob.py", "backend/nova/brand_new/x.py"):
            self.assertEqual(names([path], "backend"), EVERY["backend"], path)
            self.assertEqual(names([path], "frontend"), EVERY["frontend"], path)
        self.assertEqual(names(["frontend/src/components/Button.jsx"], "frontend"), EVERY["frontend"])

    def test_a_ci_change_and_an_unknown_base_run_everything(self):
        for changed in ([".github/workflows/ci.yml"], None):
            self.assertEqual({side: names(changed, side) for side in SIDES}, EVERY)

    def test_documentation_runs_nothing(self):
        result = select(["README.md", "backend/docs/MODULES.md"], CONFIG)
        self.assertEqual(result, {"backend": [], "backend_changed": False, "frontend": [], "frontend_changed": False})


class ModuleMapTests(unittest.TestCase):
    def test_every_test_file_belongs_to_a_module(self):
        """A new test outside every pattern would never run in CI. Add it to modules.json."""
        for side, pattern in (("backend", "test_*.py"), ("frontend", "*.test.mjs")):
            claimed = {t for module in CONFIG["modules"].values() for t in test_files(module, side)}
            existing = {f"tests/{file.name}" for file in (ROOT / side / "tests").glob(pattern)}
            self.assertEqual(existing - claimed, set())

    def test_every_pattern_still_matches_something(self):
        patterns = [p for m in CONFIG["modules"].values() for p in m["paths"]]
        patterns += [p for m in CONFIG["modules"].values() for side in SIDES for p in test_patterns(m, side)]
        patterns += [p for group in CONFIG["shared"].values() for p in group]
        self.assertEqual([p for p in patterns if not any(ROOT.glob(p))], [])

    def test_outputs_are_plain_json(self):
        json.dumps(select(None, CONFIG))


class LintTests(unittest.TestCase):
    def test_added_lines(self):
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1,2 @@\n+a\n+b\n@@ -9,2 +10,0 @@\n-c\n@@ -20 +20 @@\n+d\n"
        self.assertEqual(added_lines(diff), {"x.py": {1, 2, 20}})


class SanityTests(unittest.TestCase):
    def test_private_files_are_refused_but_examples_are_not(self):
        bad = [".env", "backend/.env", "backend/.env.local", "a/cert.pem"]
        good = ["backend/.env.example", "backend/nova/settings.py", "src/env.js"]
        self.assertEqual([p.split(":")[0] for p in find_problems(bad + good, {}, {})], bad)

    def test_conflict_text_and_new_keys_are_refused(self):
        key = "ghp_" + "a" * 36
        found = find_problems([], {"README.md": "ok\n" + "<" * 7 + " HEAD\n", "a.py": f"x\n{key}\n"}, {"a.py": {2}})
        self.assertEqual(found, ["README.md:2: merge-conflict text", "a.py:2: looks like a real key"])

    def test_old_lines_and_made_up_keys_in_tests_are_allowed(self):
        key = "ghp_" + "a" * 36
        self.assertEqual(find_problems([], {"a.py": key, "backend/tests/t.py": key}, {"backend/tests/t.py": {1}}), [])


class PreflightTests(unittest.TestCase):
    def test_a_branch_that_is_not_checked_out_is_refused(self):
        problem = push_problem(f"refs/heads/other {'1' * 40} refs/heads/other {NONE}\n", git("rev-parse", "HEAD"))
        self.assertIn("refs/heads/other is not what you have checked out", problem)

    def test_only_uday_and_vinay_may_skip(self):
        self.assertTrue(may_skip("uday-8898") and may_skip("VinaySaraswat2001"))
        self.assertFalse(may_skip("omicronian42") or may_skip(""))


if __name__ == "__main__":
    unittest.main()
