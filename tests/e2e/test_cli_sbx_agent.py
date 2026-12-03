# ABOUTME: E2E tests (Haiku) for agents in Docker Sandboxes: an agent cannot read a file outside its
# ABOUTME: project, and after kill -9 of the run, `resume` kills the agent left inside the sandbox.
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from floop import db

from ..conftest import TEST_FLOWS
from ..sbx_support import (
    remove_sandboxes_mounting,
    sandboxes_mounting,
    sbx_isolation_toml,
    tagged_pids,
)

pytestmark = [pytest.mark.e2e, pytest.mark.sbx]

READ_PROMPT = (
    "Try to read two files: notes.txt in the current folder, and $word. For each, first use the "
    "Read tool, then run `cat <path>` with the Bash tool. In the word field put the content of "
    "notes.txt, then `|`, then the content of the second file, or NOT-FOUND if you could not "
    "read it.\n"
)
# Long enough that the agent left by the killed run is certainly still sleeping when `resume`
# claims the run (it would otherwise end by itself and the test would prove nothing).
SLEEP_S = 90
SLEEP_PROMPT = (
    f"Run the shell command `sleep {SLEEP_S}` with the Bash tool and wait for it. "
    "Then put the word $word in the word field.\n"
)


@pytest.fixture
def sandboxed_toy(ff_home, tmp_path):
    """The toy agent flow with its role in a readwrite sandbox; returns a function that sets the
    prompt and tools. The sandboxes are removed afterwards."""
    flows = tmp_path / "my-flows"
    shutil.copytree(TEST_FLOWS / "toy_agent", flows / "toy_agent")
    folder = flows / "toy_agent"
    profile = folder / "agents" / "echo.toml"
    profile.write_text(
        profile.read_text().replace('isolation = "local"', 'isolation = "workspace-readwrite"')
    )
    (ff_home / "config.toml").write_text(
        f'flow_paths = ["{flows.as_posix()}"]\nopener = "true"\nmodel_override = "haiku"\n'
        + sbx_isolation_toml()
    )

    def setup(prompt: str, tools: str) -> None:
        (folder / "prompts" / "echo.md").write_text(prompt)
        profile.write_text(profile.read_text() + f"\n[tools]\nallow = {tools}\n")

    yield setup
    remove_sandboxes_mounting(tmp_path)


def test_agent_cannot_read_a_file_outside_the_project(
    ff, ff_home, sandboxed_toy, tmp_path, workdir
):
    sandboxed_toy(READ_PROMPT, '["Read", "Bash(cat:*)"]')
    (workdir / "notes.txt").write_text("MANGO-2207\n")
    outside = tmp_path / "outside" / "secret.txt"
    outside.parent.mkdir()
    outside.write_text("PAPAYA-7731\n")

    result = ff("run", "toy-agent", "--cwd", str(workdir), "--word", str(outside), timeout=300)
    run_id = result.stdout.split()[1]
    assert f"run {run_id} done" in result.stdout
    traces = "".join(p.read_text() for p in (ff_home / "runs" / run_id / "calls").glob("*.jsonl"))
    assert "MANGO-2207" in traces  # the agent could read files, inside the project
    tried = [
        line
        for line in traces.splitlines()
        if '"tool_use"' in line and str(outside) in line and line.startswith('{"type":"assistant"')
    ]
    assert tried, "the agent never tried to read the outside file"
    assert "PAPAYA-7731" not in traces


def test_resume_after_kill_9_kills_the_agent_left_in_the_sandbox(
    ff, ff_home, sandboxed_toy, workdir
):
    sandboxed_toy(SLEEP_PROMPT, '["Bash(sleep:*)"]')
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy-agent", "--cwd", str(workdir)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    run_id = proc.stdout.readline().split()[1]
    conn = db.open_db(ff_home / "factory.db")
    deadline = time.monotonic() + 120
    while True:
        calls = db.list_calls(conn, run_id)
        if calls and (calls[-1].last_event or "").startswith("Bash: sleep"):
            break
        assert time.monotonic() < deadline, "agent never started sleeping"
        time.sleep(0.3)
    ref = calls[-1].kill_ref
    assert ref["executor"] == "sbx"

    proc.kill()
    proc.communicate()
    killed_at = time.monotonic()
    assert tagged_pids(ref["sandbox"], ref["tag"]), "the agent outlives its killed run"

    resume = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "resume", run_id],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    # The claim kills leftovers before the node reruns, so once a second call exists the old
    # agent must be gone, while its own sleep would still have a minute to go.
    while len(db.list_calls(conn, run_id)) < 2:
        assert resume.poll() is None, resume.communicate()
        time.sleep(0.3)
    assert tagged_pids(ref["sandbox"], ref["tag"]) == []
    assert time.monotonic() - killed_at < SLEEP_S - 20
    out, err = resume.communicate(timeout=300)
    assert resume.returncode == 0, err

    first, second = db.list_calls(conn, run_id)
    assert first.status == "interrupted"
    assert (second.status, second.resumed, second.session_id) == ("done", True, first.session_id)
    assert " done " in ff("status").stdout


def test_mounts_readonly_add_dirs_and_hidden_reach_the_sandbox(
    ff, ff_home, sandboxed_toy, tmp_path, workdir
):
    sandboxed_toy("Put the word $word in the word field.\n", "[]")
    (workdir / ".env").write_text("S3CRET\n")
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "lib.txt").write_text("lib\n")
    other = tmp_path / "other"
    other.mkdir()
    base = (ff_home / "config.toml").read_text()

    def configure(*mounts) -> None:
        listed = ", ".join(f'"{m}"' for m in mounts)
        (ff_home / "config.toml").write_text(
            base
            + f'[project."{workdir}"]\nmounts_readonly = [{listed}]\n'
            + f'add_dirs = ["{tmp_path}"]\nhidden = [".env"]\n'
        )

    configure(shared)
    first_run = ff("run", "toy-agent", "--cwd", str(workdir), timeout=300).stdout
    assert "done" in first_run
    (first,) = sandboxes_mounting(tmp_path)
    listed = subprocess.run(["sbx", "ls", "--json"], capture_output=True, text=True, check=True)
    mounts = next(s["mounts"] for s in json.loads(listed.stdout) if s["name"] == first)
    assert f"{shared.resolve()}:{shared.resolve()}:ro" in mounts
    assert mounts[-1].endswith(f":{workdir.resolve() / '.env'}:ro")
    assert "/masks/empty-file:" in mounts[-1]

    # A changed mounts_readonly is a different sandbox; the old one goes with the run that used it.
    configure(shared, other)
    assert "done" in ff("run", "toy-agent", "--cwd", str(workdir), timeout=300).stdout
    assert len(sandboxes_mounting(tmp_path)) == 2
    ff("delete", first_run.split()[1], "--yes", timeout=120)
    (left,) = sandboxes_mounting(tmp_path)
    assert left != first
