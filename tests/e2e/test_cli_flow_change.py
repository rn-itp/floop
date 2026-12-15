# ABOUTME: E2E tests for flow changes on a run: --accept-flow-change accepts one change once and
# ABOUTME: stores its hash; --force implies it; only --force takes over a live process.
import os
import shutil
import signal
import subprocess
import sys

import pytest

from floop import db

from ..conftest import EXAMPLES, only_flows
from .cli_support import run_id_of, status_of
from .test_cli_runs import wait_for_steps

pytestmark = pytest.mark.e2e


@pytest.fixture
def flow_file(ff_home, tmp_path):
    flows = tmp_path / "my-flows"
    shutil.copytree(EXAMPLES / "toy", flows / "toy")
    (ff_home / "config.toml").write_text("")
    only_flows(ff_home, flows)
    return flows / "toy" / "flow.py"


def change(flow_file, text="# changed\n"):
    with flow_file.open("a") as f:
        f.write(text)


def test_accepting_a_flow_change_is_needed_once(ff, flow_file):
    run_id = run_id_of(ff("run", "toy"))
    change(flow_file)
    refused = ff("respond", run_id, "--set", "decision=reject", check=False)
    assert refused.returncode == 3
    assert status_of(ff, run_id) == "waiting"
    ff("respond", run_id, "--set", "decision=reject", "--accept-flow-change")
    assert status_of(ff, run_id) == "waiting"
    ff("respond", run_id, "--set", "decision=reject")
    change(flow_file, "# changed again\n")
    again = ff("respond", run_id, "--set", "decision=approve", check=False)
    assert again.returncode == 3
    ff("respond", run_id, "--set", "decision=approve", "--accept-flow-change")
    assert status_of(ff, run_id) == "done"


def test_force_also_accepts_and_stores_the_change(ff, flow_file):
    run_id = run_id_of(ff("run", "toy"))
    change(flow_file)
    ff("respond", run_id, "--set", "decision=reject", "--force")
    ff("respond", run_id, "--set", "decision=approve")
    assert status_of(ff, run_id) == "done"


def test_resume_of_a_failed_run_accepts_the_change_once(ff, flow_file):
    run_id = run_id_of(ff("run", "toy", "--fail-at", "1", check=False))
    change(flow_file)
    refused = ff("resume", run_id, check=False)
    assert refused.returncode == 3
    accepted = ff("resume", run_id, "--accept-flow-change", check=False)
    assert "changed" in accepted.stderr
    again = ff("resume", run_id, check=False)
    assert "changed since" not in again.stderr


def test_accepting_the_change_never_takes_over_a_live_process(ff, ff_home, flow_file):
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    old = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy", "--sleep", "2"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        run_id = wait_for_steps(ff_home, nodes_started=2)
        old.send_signal(signal.SIGSTOP)
        with db.connect(ff_home / "factory.db") as conn:
            conn.execute("UPDATE runs SET heartbeat_at = 0 WHERE id = ?", (run_id,))
        change(flow_file)
        refused = ff("resume", run_id, "--accept-flow-change", check=False)
        assert refused.returncode == 1
        assert f"still running in pid {old.pid}" in refused.stderr
        assert old.poll() is None
        again = ff("resume", run_id, check=False)
        assert "changed since" not in again.stderr
        assert f"still running in pid {old.pid}" in again.stderr
        assert "Toy flow at round 2." in ff("resume", run_id, "--force").stdout
    finally:
        old.send_signal(signal.SIGCONT)
        old.kill()
        old.wait()


def test_resume_force_stores_the_change_and_a_second_change_is_refused(ff, flow_file):
    run_id = run_id_of(ff("run", "toy", "--fail-at", "1", check=False))
    change(flow_file)
    forced = ff("resume", run_id, "--force", check=False)
    assert "changed" in forced.stderr
    assert "changed since" not in ff("resume", run_id, check=False).stderr
    change(flow_file, "# changed again\n")
    assert ff("resume", run_id, check=False).returncode == 3
