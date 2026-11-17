# ABOUTME: E2E tests for agent calls through the real CLI: the toy-agent flow makes one Haiku call,
# ABOUTME: `show` lists it, `show --call N` prints its trace, and a refused profile runs nothing.
import shutil

import pytest

from ..conftest import REPO

pytestmark = pytest.mark.e2e


def run_id_of(result) -> str:
    first = result.stdout.splitlines()[0]
    assert first.startswith("run ")
    return first.split()[1]


def test_agent_call_is_listed_and_traced(ff, workdir):
    result = ff("run", "toy-agent", "--cwd", str(workdir), "--word", "kiwi", timeout=180)
    run_id = run_id_of(result)
    assert f"run {run_id} done" in result.stdout

    shown = ff("show", run_id).stdout
    calls = shown.split("calls:\n", 1)[1].split("\ncommands:", 1)[0].splitlines()
    assert len(calls) == 1
    assert calls[0].split()[:4] == ["1", "ask", "echo", "done"]

    trace = ff("show", run_id, "--call", "1").stdout
    assert "[init] model" in trace
    assert '"word": "kiwi"' in trace
    assert "[result] success" in trace


def test_show_unknown_call_fails(ff, tmp_path):
    run_id = run_id_of(ff("run", "toy", "--rounds", "1"))
    result = ff("show", run_id, "--call", "99", check=False)
    assert result.returncode == 1
    assert "error: run " in result.stderr and "99" in result.stderr


def test_refused_profile_stops_the_run_before_it_starts(ff, ff_home, tmp_path, workdir):
    flows = tmp_path / "my-flows"
    shutil.copytree(REPO / "flows" / "toy_agent", flows / "toy_agent")
    profile = flows / "toy_agent" / "agents" / "echo.toml"
    profile.write_text(profile.read_text() + '\n[tools]\nallow = ["Reed"]\n')
    config = (ff_home / "config.toml").read_text()
    (ff_home / "config.toml").write_text(
        config.replace((REPO / "flows").as_posix(), flows.as_posix())
    )
    result = ff("run", "toy-agent", "--cwd", str(workdir), check=False)
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert "Reed" in result.stderr and "echo.toml" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""
    assert len(ff("status").stdout.splitlines()) == 1  # header only: no run was created


def test_profile_below_min_executor_stops_the_run_before_it_starts(ff, ff_home, workdir):
    config = (ff_home / "config.toml").read_text()
    (ff_home / "config.toml").write_text('min_executor = "sbx"\n' + config)
    result = ff("run", "toy-agent", "--cwd", str(workdir), check=False)
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert "echo.toml" in result.stderr and 'below min_executor = "sbx"' in result.stderr
    assert "Traceback" not in result.stderr
    assert len(ff("status").stdout.splitlines()) == 1  # header only: no run was created
