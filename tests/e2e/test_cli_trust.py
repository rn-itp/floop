# ABOUTME: E2E tests for trusting a project before running its flows: no terminal gives an error
# ABOUTME: that names `floop trust`, a real pty gives the question, and general flows ask nothing.
import json
import os
import pty
import select
import shutil
import subprocess
import sys

import pytest

from ..conftest import EXAMPLES

pytestmark = pytest.mark.e2e


@pytest.fixture
def project(tmp_path):
    """A project with the toy flow as `ptoy` whose flow.py writes a marker file when imported."""
    project = tmp_path / "proj"
    folder = project / ".floop" / "flows" / "ptoy"
    shutil.copytree(EXAMPLES / "toy", folder)
    marker = tmp_path / "imported"
    source = (folder / "flow.py").read_text()
    (folder / "flow.py").write_text(
        f"from pathlib import Path as _P\n_P({str(marker)!r}).write_text('x')\n" + source
    )
    return project


def marker(tmp_path):
    return tmp_path / "imported"


def stored(ff_home):
    path = ff_home / "trusted.json"
    return json.loads(path.read_text())["projects"] if path.exists() else []


def in_pty(ff_home, cwd, args, answer):
    """Run floop with a real terminal, type `answer` at the question; (exit code, output)."""
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", *args],
        env=env,
        cwd=cwd,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    output = b""
    answered = False
    try:
        while True:
            ready, _, _ = select.select([master], [], [], 60)
            if not ready:
                proc.kill()
                raise AssertionError(
                    f"timed out; output so far:\n{output.decode(errors='replace')}"
                )
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
            if not answered and b"[y/N]" in output:
                os.write(master, answer.encode() + b"\n")
                answered = True
        return proc.wait(timeout=60), output.decode(errors="replace")
    finally:
        os.close(master)


def test_run_and_graph_without_a_terminal_fail_and_name_floop_trust(ff, project, tmp_path):
    for args in (["run", "ptoy", "--rounds", "1"], ["graph", "ptoy"]):
        result = ff(*args, "--dir", str(project), check=False)
        assert result.returncode == 1, args
        assert f"floop trust {project}" in result.stderr
    assert not marker(tmp_path).exists()


def test_detach_without_a_terminal_fails_before_it_detaches(ff, ff_home, project, tmp_path):
    result = ff("run", "ptoy", "--dir", str(project), "--detach", check=False)
    assert result.returncode == 1
    assert f"floop trust {project}" in result.stderr
    assert not marker(tmp_path).exists()
    assert stored(ff_home) == []


def test_a_general_flow_runs_in_any_folder_without_a_question(ff, ff_home):
    out = ff("run", "toy", "--rounds", "1").stdout
    assert "gate:" in out
    assert stored(ff_home) == []


def test_after_trust_run_works_and_dir_works_from_another_folder(ff, ff_home, project, tmp_path):
    assert ff("trust", str(project)).stdout.strip() == f"trusted {project}"
    assert stored(ff_home) == [str(project)]
    assert "gate:" in ff("run", "ptoy", "--rounds", "1", "--dir", str(project)).stdout
    assert "gate:" in ff("run", "ptoy", "--dir", str(project), "--rounds", "1").stdout
    ff("graph", "ptoy", "--dir", str(project))


def test_trust_with_no_argument_trusts_the_current_folder(ff_home, project):
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    done = subprocess.run(
        [sys.executable, "-m", "floop.cli", "trust"],
        env=env,
        cwd=project,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert stored(ff_home) == [str(project.resolve())]


def test_trust_on_a_folder_without_flows_fails_and_stores_nothing(ff, ff_home, tmp_path):
    (tmp_path / "bare").mkdir()
    result = ff("trust", str(tmp_path / "bare"), check=False)
    assert result.returncode == 1
    assert str(tmp_path / "bare" / ".floop" / "flows") in result.stderr
    assert stored(ff_home) == []


def test_yes_at_the_question_stores_the_trust_and_runs(ff_home, project, tmp_path):
    code, output = in_pty(ff_home, project, ["run", "ptoy", "--rounds", "1"], "y")
    assert code == 0, output
    assert f"Run flows from {project}? They run code on this machine." in output
    assert stored(ff_home) == [str(project.resolve())]
    assert marker(tmp_path).exists()


def test_no_at_the_question_exits_1_and_stores_nothing(ff_home, project, tmp_path):
    code, output = in_pty(ff_home, project, ["run", "ptoy", "--rounds", "1"], "n")
    assert code == 1, output
    assert stored(ff_home) == []
    assert not marker(tmp_path).exists()


def test_a_change_to_the_flow_code_of_a_trusted_project_asks_nothing_new(ff, project):
    ff("trust", str(project))
    flow = project / ".floop" / "flows" / "ptoy" / "flow.py"
    flow.write_text(flow.read_text() + "\n# changed\n")
    assert "gate:" in ff("run", "ptoy", "--rounds", "1", "--dir", str(project)).stdout


def test_trust_through_a_symlinked_path_gives_one_entry(ff, ff_home, project, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(project)
    ff("trust", str(link))
    ff("trust", str(project))
    assert stored(ff_home) == [str(project.resolve())]
