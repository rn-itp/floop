# ABOUTME: Unit tests for the pure parts of the command log: log file names, the shortened argv
# ABOUTME: `show` prints, and the status a command gets from how it ended.
import pytest

from floop.command_log import (
    DONE,
    INTERRUPTED,
    TIMED_OUT,
    command_status,
    log_file_name,
    short_argv,
)

pytestmark = pytest.mark.unit


def test_log_file_name_pads_the_seq_to_three_digits():
    assert log_file_name(7, "verify") == "007-verify.log"
    assert log_file_name(1234, "verify") == "1234-verify.log"


def test_log_file_name_keeps_the_node_out_of_other_folders():
    assert log_file_name(1, "a/b c") == "001-a-b-c.log"
    assert log_file_name(2, "-") == "002--.log"


def test_short_argv_quotes_words_with_spaces():
    assert short_argv(["sh", "-c", "echo hi"]) == "sh -c 'echo hi'"


def test_short_argv_keeps_exactly_sixty_characters():
    argv = ["x" * 60]
    assert short_argv(argv) == "x" * 60


def test_short_argv_cuts_longer_commands_to_sixty_characters():
    shown = short_argv(["sh", "-c", "y" * 100])
    assert len(shown) == 60
    assert shown.endswith("…")
    assert shown.startswith("sh -c ")


@pytest.mark.parametrize(
    ("exit_code", "timed_out", "raised", "expected"),
    [
        (0, False, False, DONE),
        (3, False, False, DONE),
        (None, True, False, TIMED_OUT),
        (None, False, True, INTERRUPTED),
        (0, True, True, TIMED_OUT),
    ],
)
def test_command_status(exit_code, timed_out, raised, expected):
    assert command_status(exit_code, timed_out=timed_out, raised=raised) == expected
