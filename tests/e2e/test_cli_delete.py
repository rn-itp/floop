# ABOUTME: E2E tests (no LLM) for `flow-factory delete`, the CLI as a subprocess on the toy flow:
# ABOUTME: a waiting run is deleted or kept by the answer; a running one needs --force.
import os
import re
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.e2e


def run_id_of(stdout):
    return re.search(r"^run (\S+)", stdout, re.M).group(1)


def listed(ff):
    return ff("status").stdout


def test_delete_a_waiting_run(ff, ff_home):
    run_id = run_id_of(ff("run", "toy").stdout)
    done = ff("delete", run_id, "--yes")
    assert done.stdout == f"deleted run {run_id}\n"
    assert run_id not in listed(ff)
    assert not (ff_home / "runs" / run_id).exists()
    shown = ff("show", run_id, check=False)
    assert shown.returncode == 1 and f"unknown run {run_id}" in shown.stderr


def test_answering_no_keeps_the_run(ff, ff_home):
    run_id = run_id_of(ff("run", "toy").stdout)
    refused = ff("delete", run_id, input="n\n", check=False)
    assert refused.returncode == 1
    assert f"delete run {run_id} (toy, waiting)? [y/N]" in refused.stdout
    assert run_id in listed(ff)
    assert (ff_home / "runs" / run_id).is_dir()


def test_answering_yes_deletes(ff):
    run_id = run_id_of(ff("run", "toy").stdout)
    ff("delete", run_id, input="y\n")
    assert run_id not in listed(ff)


def test_unknown_run_exits_1(ff):
    result = ff("delete", "nope", "--yes", check=False)
    assert result.returncode == 1
    assert "no run nope" in result.stderr


def test_a_running_run_needs_force(ff, ff_home):
    env = {**os.environ, "FLOW_FACTORY_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "flow_factory.cli", "run", "toy", "--sleep", "30"],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        run_id = run_id_of(proc.stdout.readline())
        deadline = time.monotonic() + 30
        while "running" not in listed(ff):
            assert time.monotonic() < deadline
            time.sleep(0.1)
        refused = ff("delete", run_id, "--yes", check=False)
        assert refused.returncode == 1
        assert f"run {run_id} is running; stop it first, or use --force" in refused.stderr
        assert run_id in listed(ff)
        assert proc.poll() is None

        ff("delete", run_id, "--yes", "--force")
        proc.wait(timeout=30)
        assert proc.returncode != 0
        assert run_id not in listed(ff)
        assert not (ff_home / "runs" / run_id).exists()
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()
