# ABOUTME: Integration tests for stopping a run's processes (sleep) with real subprocesses: the
# ABOUTME: tracked kill functions, refusing new processes, and a command killed mid-way.
import subprocess
import threading
import time

import pytest

from floop import db, stopping
from floop.command_log import CommandLog
from floop.config import Config
from floop.executor import LocalExecutor

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def clean_state():
    stopping.reset()
    yield
    stopping.reset()


def test_stop_all_runs_every_tracked_kill_and_refuses_new_ones():
    killed = []
    with stopping.tracked(lambda: killed.append("a")), stopping.tracked(lambda: killed.append("b")):
        assert not stopping.stopping()
        stopping.stop_all()
        assert sorted(killed) == ["a", "b"]
        assert stopping.stopping()
        with pytest.raises(stopping.RunStopping):
            stopping.check()
    with pytest.raises(stopping.RunStopping), stopping.tracked(lambda: None):
        pass
    stopping.reset()
    stopping.check()


def test_a_finished_process_is_not_killed_again():
    killed = []
    with stopping.tracked(lambda: killed.append("done")):
        pass
    stopping.stop_all()
    assert killed == []


def test_run_stopping_is_not_an_exception_a_flow_would_catch():
    assert issubclass(stopping.RunStopping, KeyboardInterrupt)
    assert not issubclass(stopping.RunStopping, Exception)


def test_a_command_in_another_thread_is_killed_and_recorded_interrupted(tmp_path):
    home = tmp_path / "ff-home"
    run_dir = home / "runs" / "r1"
    run_dir.mkdir(parents=True)
    work = tmp_path / "work"
    work.mkdir()
    config = Config(home=home, flow_paths=[], opener=None)
    executor = LocalExecutor(commands=CommandLog(config, "r1", run_dir))
    pidfile = work / "pid"
    outcome = {}

    def run():
        try:
            executor.run(["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"], cwd=work)
        except BaseException as exc:
            outcome["raised"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    deadline = time.monotonic() + 5
    while not pidfile.exists() or not pidfile.read_text().strip():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    started = time.monotonic()
    stopping.stop_all()
    thread.join(10)
    assert time.monotonic() - started < 5
    assert isinstance(outcome["raised"], stopping.RunStopping)
    grandchild = int(pidfile.read_text())
    assert subprocess.run(["kill", "-0", str(grandchild)], capture_output=True).returncode != 0
    (row,) = db.list_commands(db.open_db(home / "factory.db"), "r1")
    assert row.status == "interrupted"


def test_no_command_starts_while_stopping(tmp_path):
    stopping.stop_all()
    with pytest.raises(stopping.RunStopping):
        LocalExecutor().run(["true"], cwd=tmp_path)
