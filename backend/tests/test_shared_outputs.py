"""Generated outputs are copied to shared storage under the signed-in user, never under a guessed one."""

import json
import os
import tempfile
import unittest
from unittest import mock

from nova.observability.logger import user_id_ctx
from nova.settings import settings
from nova.storage import shared_files
from nova.tools.builtin.generate_report import ReportGeneratorTool


class SharedOutputTests(unittest.TestCase):
    def setUp(self):
        self.shared = tempfile.mkdtemp()
        self.cwd = tempfile.mkdtemp()
        for patcher in (mock.patch.object(settings, "NOVA_SHARED_FILES", "local"),
                        mock.patch.object(settings, "NOVA_SHARED_DIR", self.shared),
                        mock.patch.object(ReportGeneratorTool, "_professionalize_with_llm",
                                          lambda self, content, title, persona=None: f"# {title}\n\n{content}")):
            patcher.start()
            self.addCleanup(patcher.stop)
        shared_files.reset_store()
        self.addCleanup(shared_files.reset_store)
        old = os.getcwd()
        os.chdir(self.cwd)
        self.addCleanup(os.chdir, old)

    def run_report(self, user):
        token = user_id_ctx.set(user)
        try:
            return json.loads(ReportGeneratorTool()._run(content="Sales went up.", title="Q4 Sales"))
        finally:
            user_id_ctx.reset(token)

    def shared_names(self, user):
        folder = os.path.join(self.shared, "outputs", user)
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def test_report_is_shared(self):
        result = self.run_report("alice")
        self.assertEqual(result["status"], "success")
        names = self.shared_names("alice")
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith("Report_") and names[0].endswith(".md"))

    def test_share_failure_does_not_fail_the_tool(self):
        with mock.patch.object(shared_files.LocalStore, "put", side_effect=OSError("disk full")):
            self.assertEqual(self.run_report("alice")["status"], "success")

    def test_unknown_user_output_is_not_shared(self):
        self.run_report("system")
        self.assertFalse(os.path.isdir(os.path.join(self.shared, "outputs")))

    def test_share_output_is_a_no_op_when_off(self):
        path = os.path.join(self.cwd, "x.txt")
        with open(path, "w") as fh:
            fh.write("x")
        with mock.patch.object(settings, "NOVA_SHARED_FILES", ""):
            shared_files.share_output(path)
        self.assertEqual(os.listdir(self.shared), [])


if __name__ == "__main__":
    unittest.main()
