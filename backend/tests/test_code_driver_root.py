"""The driver stops when its folder is deleted or moved."""

import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nova.code.driver import __main__ as driver


class RootGoneTests(unittest.TestCase):
    def test_the_driver_stops_when_the_folder_goes(self):
        root = Path(tempfile.mkdtemp())

        async def forever(*args, **kwargs):
            await asyncio.sleep(60)

        async def scenario():
            task = asyncio.create_task(driver.drive("http://x", "cs_1", "t", mock.Mock(root=root)))
            await asyncio.sleep(0.05)
            self.assertFalse(task.done())
            shutil.rmtree(root)
            return await asyncio.wait_for(task, 5)

        with mock.patch.object(driver, "run", forever), mock.patch.object(driver, "ROOT_CHECK_SECONDS", 0.05):
            self.assertEqual(asyncio.run(scenario()), 1)


if __name__ == "__main__":
    unittest.main()


def test_stopping_a_command_on_linux_takes_its_child_programs_too():
    # killing only the shell left the program it started running, and holding the output open
    from unittest import mock

    from nova.code.driver import workspace

    proc = mock.Mock(pid=4321)
    with mock.patch.object(workspace.os, "name", "posix"), \
            mock.patch.object(workspace.os, "killpg", create=True) as killpg:
        workspace._kill_tree(proc)
    assert killpg.call_args.args[0] == 4321
