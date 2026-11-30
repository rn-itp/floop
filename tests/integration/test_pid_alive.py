# ABOUTME: Integration test for run_status.pid_alive on a real child process: once the process
# ABOUTME: has exited and been reaped, its pid is not alive.
import subprocess

import pytest

from floop.run_status import pid_alive

pytestmark = pytest.mark.integration


def test_pid_alive_false_for_finished_process():
    proc = subprocess.Popen(["true"])
    proc.wait()
    assert not pid_alive(proc.pid)
