# ABOUTME: E2E tests for config errors: a missing or broken config.toml gives a one-line error
# ABOUTME: and exit code 2, never a traceback.
import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.e2e


def run_cli(home, *args):
    env = {**os.environ, "FLOOP_HOME": str(home)}
    return subprocess.run(
        [sys.executable, "-m", "floop.cli", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_missing_config_exits_2(tmp_path):
    result = run_cli(tmp_path, "status")
    assert result.returncode == 2
    assert result.stderr.startswith("error:")
    assert "config.toml" in result.stderr
    assert "Traceback" not in result.stderr
    assert len(result.stderr.strip().splitlines()) == 1


def test_broken_config_exits_2(tmp_path):
    (tmp_path / "config.toml").write_text("opener = [\n")
    result = run_cli(tmp_path, "status")
    assert result.returncode == 2
    assert "config.toml" in result.stderr
    assert "Traceback" not in result.stderr


def test_flow_paths_exits_2_with_the_move_instructions(tmp_path):
    (tmp_path / "config.toml").write_text('flow_paths = ["/x"]\n')
    result = run_cli(tmp_path, "list")
    assert result.returncode == 2
    assert "flow_paths" in result.stderr
    assert "~/.floop/flows/<name>/" in result.stderr
    assert "Traceback" not in result.stderr


def test_project_env_with_a_factory_name_exits_2(tmp_path):
    (tmp_path / "config.toml").write_text('[project."/p"]\nenv = { FLOOP_X = "1" }\n')
    result = run_cli(tmp_path, "status")
    assert result.returncode == 2
    assert result.stderr.startswith("error:")
    assert "FLOOP_X" in result.stderr
    assert "Traceback" not in result.stderr


def test_tui_with_a_missing_config_exits_2_before_starting(tmp_path):
    result = run_cli(tmp_path, "tui")
    assert result.returncode == 2
    assert result.stderr.startswith("error:") and "config.toml" in result.stderr
    assert "Traceback" not in result.stderr
