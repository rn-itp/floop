# ABOUTME: The milestone 4 check on implement-review (Haiku, tiny repo): the implementer session
# ABOUTME: is compacted before the gate, round 2 is killed mid-call, and resume continues it.
import os
import shutil
import subprocess
import sys
import time

import pytest

from flow_factory import db

from ..conftest import REPO

pytestmark = [pytest.mark.e2e, pytest.mark.slow]

PLAN = "# Plan\n\nCreate a file `hello.txt` in the repository root containing exactly: hello\n"
NOTE = (
    "Before anything else, run the shell command `sleep 20` with Bash and wait for it. "
    "Then add a second line `world` to hello.txt."
)


def git(repo, *args) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def setup(ff_home, tmp_path):
    flows = tmp_path / "my-flows"
    shutil.copytree(REPO / "flows" / "implement_review", flows / "implement_review")
    profile = flows / "implement_review" / "agents" / "implementer.toml"
    profile.write_text(profile.read_text().replace('"Write",', '"Write", "Bash(sleep:*)",'))
    prompt = flows / "implement_review" / "prompts" / "implementer.md"
    text = prompt.read_text()
    assert "only run `mvn …`," in text
    prompt.write_text(text.replace("only run `mvn …`,", "only run `mvn …`, `sleep …`,"))
    config = (ff_home / "config.toml").read_text()
    (ff_home / "config.toml").write_text(
        "compact_before_gate_above_tokens = 1\n"
        + config.replace((REPO / "flows").as_posix(), flows.as_posix())
    )
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "user.email", "t@t")
    (repo / "README.md").write_text("A scratch repo.\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    plan = tmp_path / "plan.mdx"
    plan.write_text(PLAN)
    return repo, plan


def calls_of(conn, run_id, node, round_, kind="call"):
    return [
        c for c in db.list_calls(conn, run_id) if (c.node, c.round, c.kind) == (node, round_, kind)
    ]


def test_compacted_before_gate_and_killed_round_continues(ff, ff_home, setup):
    repo, plan = setup
    first = ff(
        "run",
        "implement-review",
        "--project",
        str(repo),
        "--plan",
        str(plan),
        "--key",
        "K-1",
        "--test-cmd",
        "test -f hello.txt",
        "--max-rounds",
        "1",
        timeout=600,
    )
    run_id = first.stdout.splitlines()[0].split()[1]
    assert "gate: K-1 round 1:" in first.stdout
    conn = db.open_db(ff_home / "factory.db")
    [compaction] = calls_of(conn, run_id, "compact", 1, kind="compact")
    assert (compaction.role, compaction.status) == ("implementer", "done")

    env = {**os.environ, "FLOW_FACTORY_HOME": str(ff_home)}
    respond = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "flow_factory.cli",
            "respond",
            run_id,
            "--set",
            "decision=reject",
            "--set",
            f"note={NOTE}",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 180
    while not any(
        (c.last_event or "").startswith("Bash: sleep")
        for c in calls_of(conn, run_id, "implement", 2)
    ):
        assert time.monotonic() < deadline, "round 2 never started sleeping"
        assert respond.poll() is None, "respond ended before the kill"
        time.sleep(0.3)
    respond.kill()
    respond.wait()

    resumed = ff("resume", run_id, timeout=600)
    assert "gate: K-1 round 2:" in resumed.stdout

    assert len(calls_of(conn, run_id, "implement", 1)) == 1  # round 1 not redone
    killed, continued = calls_of(conn, run_id, "implement", 2)[:2]
    assert killed.status == "interrupted"
    assert (continued.status, continued.resumed) == ("done", True)
    # Round 2 resumed the session the gate compaction left, after it ended.
    assert killed.session_id == continued.session_id == compaction.session_id
    assert compaction.ended_at <= killed.started_at
    steps = [s.node for s in db.list_steps(conn, run_id)]
    assert steps.count("setup") == 1

    done = ff("respond", run_id, "--set", "decision=approve", timeout=120)
    assert f"run {run_id} done" in done.stdout
