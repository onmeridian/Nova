"""An npm install takes minutes: commands get that long, and the server waits for them."""

from nova.code.driver import workspace
from nova.code.runtime import driver_wait
from nova.code.tools import TOOL_SCHEMAS


def test_commands_get_ten_minutes_unless_told_otherwise_and_at_most_fifteen():
    assert workspace.DEFAULT_COMMAND_SECONDS == 600
    assert workspace.MAX_COMMAND_SECONDS == 900


def test_the_server_waits_longer_than_the_command_may_run():
    assert driver_wait("run_command", {"command": "npm install"}, 150) == 630
    assert driver_wait("run_command", {"timeout_seconds": 900}, 150) == 930
    assert driver_wait("run_command", {"timeout_seconds": 99999}, 150) == 930
    assert driver_wait("run_command", {"timeout_seconds": 5}, 150) == 150
    assert driver_wait("read_file", {}, 150) == 150


def test_the_agent_is_told_the_new_limit():
    assert "900" in str(TOOL_SCHEMAS) and "Times out after 120 s" not in str(TOOL_SCHEMAS)
