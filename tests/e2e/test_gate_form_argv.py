# ABOUTME: E2E test for gate_form's argv: the respond command it builds really answers the gate of
# ABOUTME: a waiting toy run, which then finishes in the background.
import os
import signal
import subprocess

import pytest

from floop.gate_form import respond_argv

from ..conftest import pid_alive, wait_for
from .test_cli_detach import row_pid
from .test_cli_runs import run_id_of, status_of

pytestmark = pytest.mark.e2e


def test_respond_argv_answers_a_waiting_run(ff, ff_home):
    run_id = run_id_of(ff("run", "toy", "--rounds", "1"))
    assert status_of(ff, run_id) == "waiting"
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    result = subprocess.run(
        respond_argv(run_id, {"decision": "approve"}),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    pid = row_pid(ff_home, run_id)
    try:
        wait_for(lambda: status_of(ff, run_id) == "done", timeout=20)
        wait_for(lambda: not pid_alive(pid), timeout=20)
    finally:
        if pid_alive(pid):
            os.kill(pid, signal.SIGKILL)
    assert "status   done" in ff("show", run_id).stdout.splitlines()
