# ABOUTME: E2E tests (no LLM) for `floop delete`, the CLI as a subprocess on the toy flow:
# ABOUTME: a waiting run is deleted or kept by the answer; a running one needs --force.
import os
import re
import sqlite3
import subprocess
import sys
import time

import pytest

from floop import db

pytestmark = pytest.mark.e2e


def run_id_of(stdout):
    return re.search(r"^run (\S+)", stdout, re.M).group(1)


def listed(ff):
    return ff("status").stdout


def test_delete_a_waiting_run(ff, ff_home):
    run_id = run_id_of(ff("run", "toy").stdout)
    done = ff("delete", run_id, "--yes")
    assert done.stdout.endswith("deleted 1 run(s)\n")
    assert run_id not in listed(ff)
    assert not (ff_home / "runs" / run_id).exists()
    shown = ff("show", run_id, check=False)
    assert shown.returncode == 1 and f"unknown run {run_id}" in shown.stderr


def test_answering_no_keeps_the_run(ff, ff_home):
    run_id = run_id_of(ff("run", "toy").stdout)
    refused = ff("delete", run_id, input="n\n", check=False)
    assert refused.returncode == 1
    assert "delete this run? [y/N]" in refused.stdout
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
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy", "--sleep", "30"],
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


def test_a_dead_runs_open_agent_call_is_killed(ff, ff_home, tmp_path):
    run_id = run_id_of(ff("run", "toy").stdout)
    script = tmp_path / "claude-agent.sh"
    script.write_text("#!/bin/sh\nsleep 30 &\nwait\n")
    script.chmod(0o755)
    agent = subprocess.Popen([str(script)], start_new_session=True)
    try:
        conn = db.open_db(ff_home / "factory.db")
        seq = db.call_started(conn, run_id, "n", None, "r", "sess", False)
        db.call_pid(conn, run_id, seq, agent.pid)
        conn.close()
        ff("delete", run_id, "--yes")
        agent.wait(timeout=10)
        assert run_id not in listed(ff)
    finally:
        agent.kill()
        agent.wait()


def break_flow_dir(ff_home, run_id, tmp_path):
    conn = sqlite3.connect(ff_home / "factory.db")
    conn.execute("UPDATE runs SET flow_dir = ? WHERE id = ?", (str(tmp_path / "gone"), run_id))
    conn.commit()
    conn.close()


def test_an_unloadable_flow_refuses_without_force(ff, ff_home, tmp_path):
    run_id = run_id_of(ff("run", "toy").stdout)
    break_flow_dir(ff_home, run_id, tmp_path)
    refused = ff("delete", run_id, "--yes", check=False)
    assert refused.returncode == 1
    assert "cannot load flow toy" in refused.stderr and "--force" in refused.stderr
    assert run_id in listed(ff)


def test_an_unloadable_flow_is_deleted_with_force_and_a_warning(ff, ff_home, tmp_path):
    run_id = run_id_of(ff("run", "toy").stdout)
    break_flow_dir(ff_home, run_id, tmp_path)
    done = ff("delete", run_id, "--yes", "--force")
    assert done.stdout.endswith("deleted 1 run(s)\n")
    assert "its cleanup was skipped" in done.stderr
    assert run_id not in listed(ff)
    assert not (ff_home / "runs" / run_id).exists()


def finished(ff):
    run_id = run_id_of(ff("run", "toy").stdout)
    ff("respond", run_id, "--set", "decision=approve")
    return run_id


def age(ff_home, run_id, days):
    conn = sqlite3.connect(ff_home / "factory.db")
    conn.execute(
        "UPDATE runs SET updated_at = ? WHERE id = ?", (time.time() - days * 86400, run_id)
    )
    conn.commit()
    conn.close()


def test_several_ids_are_deleted_at_once(ff, ff_home):
    ids = [run_id_of(ff("run", "toy").stdout) for _ in range(3)]
    done = ff("delete", ids[0], ids[1], input="y\n")
    assert "2 run(s) to delete" in done.stdout
    assert "delete these 2 runs? [y/N]" in done.stdout
    assert "deleted 2 run(s)" in done.stdout
    assert ids[0] not in listed(ff) and ids[1] not in listed(ff) and ids[2] in listed(ff)


def test_an_unknown_id_among_several_deletes_nothing(ff):
    run_id = run_id_of(ff("run", "toy").stdout)
    result = ff("delete", run_id, "nope", "--yes", check=False)
    assert result.returncode == 1 and "no run nope" in result.stderr
    assert run_id in listed(ff)


def test_older_than_dry_run_lists_and_changes_nothing(ff, ff_home):
    run_id = finished(ff)
    age(ff_home, run_id, 40)
    result = ff("delete", "--older-than", "30d", "--dry-run")
    assert run_id in result.stdout and "1 run(s) to delete" in result.stdout
    assert "deleted" not in result.stdout
    assert (ff_home / "runs" / run_id).is_dir()


def test_older_than_deletes_only_old_done_runs(ff, ff_home):
    old, recent = finished(ff), finished(ff)
    waiting = run_id_of(ff("run", "toy").stdout)
    age(ff_home, old, 40)
    age(ff_home, waiting, 40)
    done = ff("delete", "--older-than", "30d", "--yes")
    assert "deleted 1 run(s)" in done.stdout
    shown = listed(ff)
    assert old not in shown and recent in shown and waiting in shown


def test_nothing_older_prints_nothing_to_delete(ff):
    finished(ff)
    assert ff("delete", "--older-than", "30d", "--yes").stdout == "nothing to delete\n"


@pytest.mark.parametrize(
    "args,message",
    [
        (["x", "--older-than", "30d"], "give run ids or --older-than, not both"),
        ([], "give run ids, --older-than or --sandboxes"),
        (["--include-failed"], "--include-failed needs --older-than"),
        (["x", "--include-failed"], "--include-failed needs --older-than"),
        (["--older-than", "soon"], "30d, 12h or 45m"),
    ],
)
def test_usage_errors(ff, args, message):
    result = ff("delete", *args, check=False)
    assert result.returncode == 2 and message in result.stderr


def test_sandboxes_alone_on_a_home_without_any_removes_nothing(ff):
    result = ff("delete", "--sandboxes", "--yes")
    assert result.stdout == "nothing to delete\n"


def test_sandboxes_dry_run_prints_nothing_to_remove(ff):
    result = ff("delete", "--sandboxes", "--dry-run")
    assert result.stdout == "nothing to delete\n"


def test_sandboxes_with_ids_deletes_the_runs(ff):
    run_id = run_id_of(ff("run", "toy").stdout)
    done = ff("delete", run_id, "--sandboxes", "--yes")
    assert done.stdout.endswith("deleted 1 run(s)\n")
    assert run_id not in listed(ff)


def test_sandboxes_does_not_allow_ids_with_older_than(ff):
    result = ff("delete", "x", "--older-than", "30d", "--sandboxes", check=False)
    assert result.returncode == 2 and "give run ids or --older-than, not both" in result.stderr
