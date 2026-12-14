# ABOUTME: Unit tests for the pure parts of `floop sleep` / `floop wake`: which runs they take,
# ABOUTME: and the lines they print.
from pathlib import Path

import pytest

from floop import sleep_wake
from floop.db import RunRow

pytestmark = pytest.mark.unit


def run(run_id: str, status: str, alias: str | None = None) -> RunRow:
    return RunRow(run_id, "toy", Path("/f"), "h", "{}", status, None, None, 1.0, 1.0, None, alias)


def test_a_run_is_named_by_its_alias_else_its_id():
    assert sleep_wake.ref(run("toy-1", "running", "fix-login")) == "fix-login"
    assert sleep_wake.ref(run("toy-1", "running")) == "toy-1"


def test_sleep_takes_the_runs_shown_running():
    runs = [run("a", "running"), run("b", "running"), run("c", "waiting"), run("d", "asleep")]
    shown = {"a": "running", "b": "dead", "c": "waiting", "d": "asleep"}
    assert [r.id for r in sleep_wake.to_sleep(runs, shown)] == ["a"]


def test_wake_takes_the_asleep_runs_oldest_first():
    older = RunRow("o", "toy", Path("/f"), "h", "{}", "asleep", None, None, 1.0, 1.0, None)
    newer = RunRow("n", "toy", Path("/f"), "h", "{}", "asleep", None, None, 2.0, 2.0, None)
    assert [r.id for r in sleep_wake.to_wake([newer, run("w", "waiting"), older])] == ["o", "n"]


def test_the_line_for_a_stopped_run_says_how_it_ended():
    assert sleep_wake.stopped_line(run("toy-1", "running", "a"), "asleep") == "a  asleep"
    assert sleep_wake.stopped_line(run("toy-1", "running"), "waiting") == "toy-1  waiting"
    assert sleep_wake.stopped_line(run("toy-1", "running", "a"), "dead") == (
        "a  dead (its process is gone; continue it with: floop resume a)"
    )


def test_a_run_whose_flow_changed_is_skipped_with_how_to_resume_it():
    assert sleep_wake.skipped_line(run("toy-1", "asleep", "a")) == (
        "warning: skipped a: flow toy changed since the run started; "
        "resume it with: floop resume a --accept-flow-change"
    )


def test_a_run_has_settled_once_it_stopped_or_woke():
    assert not sleep_wake.settled("sleep", "running")
    assert all(sleep_wake.settled("sleep", s) for s in ("asleep", "waiting", "done", "dead"))
    assert not sleep_wake.settled("wake", "asleep")
    assert sleep_wake.settled("wake", "asleep", skipped=True)
    assert all(sleep_wake.settled("wake", s) for s in ("running", "waiting", "failed"))


def test_the_screen_ends_with_what_happened():
    assert sleep_wake.screen_end("sleep", []) == "All runs asleep: safe to close the lid"
    assert sleep_wake.screen_end("sleep", [], one="busy") == "busy is asleep: r wakes it"
    assert sleep_wake.screen_end("wake", []) == "All runs awake"
    assert sleep_wake.screen_end("wake", ["a", "b"]) == (
        "Awake, except a, b: their flow changed "
        "(resume each with: floop resume <run> --accept-flow-change)"
    )


def test_a_flow_changed_when_its_folder_no_longer_has_the_runs_hash(tmp_path):
    from floop.flow_hash import flow_hash

    (tmp_path / "flow.py").write_text("x = 1\n")
    same = RunRow("r", "toy", tmp_path, flow_hash(tmp_path), "{}", "asleep", None, None, 1, 1, None)
    assert not sleep_wake.flow_changed(same)
    (tmp_path / "flow.py").write_text("x = 2\n")
    assert sleep_wake.flow_changed(same)
