# ABOUTME: Integration tests for deleting a run: folder, factory.db rows and checkpoint thread go,
# ABOUTME: another run stays; the flow's delete hook runs first; implement-review's worktree hook.
import io
import re
import sqlite3
import subprocess
import time

import pytest

from floop import db
from floop.config import load_config
from floop.context import FlowContext
from floop.deletion import delete_run, latest_state, sandboxes_for_delete
from floop.discovery import find_flow
from floop.engine import start_run
from floop.executor import LocalExecutor
from floop.git import GitError, run_git

from ..flow_support import flow_module

pytestmark = pytest.mark.integration


@pytest.fixture
def config(ff_home):
    return load_config(ff_home)


def start_toy(config):
    spec = find_flow(config, "toy")
    run_id, _ = start_run(config, spec, spec.args_model(), io.StringIO())
    return spec, run_id


def counts(config, run_id):
    conn = sqlite3.connect(config.home / "factory.db")
    result = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} = ?", (run_id,)).fetchone()[
            0
        ]
        for table, col in [
            ("runs", "id"),
            ("steps", "run_id"),
            ("calls", "run_id"),
            ("checkpoints", "thread_id"),
            ("writes", "thread_id"),
        ]
    }
    conn.close()
    return result


def test_delete_removes_one_run_and_keeps_the_other(config):
    spec, doomed = start_toy(config)
    _, kept = start_toy(config)
    before = counts(config, kept)
    assert counts(config, doomed)["checkpoints"] > 0
    run = db.get_run(db.open_db(config.home / "factory.db"), doomed)

    delete_run(config, spec, run)

    assert not (config.home / "runs" / doomed).exists()
    assert set(counts(config, doomed).values()) == {0}
    assert counts(config, kept) == before
    assert (config.home / "runs" / kept).is_dir()


def test_a_failed_database_delete_keeps_the_folder_so_it_can_be_retried(config, monkeypatch):
    spec, run_id = start_toy(config)
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    monkeypatch.setattr("floop.deletion.DB_TIMEOUT_S", 0.1)
    # Another process holds the database: the deletion fails before it removed anything.
    lock = sqlite3.connect(config.home / "factory.db", isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            delete_run(config, spec, run)
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    assert (config.home / "runs" / run_id).is_dir()
    assert counts(config, run_id)["runs"] == 1

    delete_run(config, spec, run)

    assert not (config.home / "runs" / run_id).exists()
    assert set(counts(config, run_id).values()) == {0}


def test_hook_gets_the_latest_state_and_a_context(config, tmp_path):
    spec, run_id = start_toy(config)
    seen = {}

    def hook(ctx, state):
        seen.update(state=state, ctx=ctx)

    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    delete_run(config, type(spec)(**{**spec.__dict__, "delete": hook}), run)
    assert seen["state"]["round"] == 2
    assert seen["ctx"].run_id == run_id
    assert seen["ctx"].run_dir == config.home / "runs" / run_id
    assert seen["ctx"].args == spec.args_model()
    assert seen["ctx"].agent is None


def test_state_is_empty_without_a_checkpoint(config):
    assert latest_state(config, "no-such-run") == {}


def test_a_raising_hook_leaves_everything_in_place(config):
    spec, run_id = start_toy(config)
    before = counts(config, run_id)

    def hook(ctx, state):
        raise RuntimeError("cleanup failed")

    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    with pytest.raises(RuntimeError, match="cleanup failed"):
        delete_run(config, type(spec)(**{**spec.__dict__, "delete": hook}), run)
    assert (config.home / "runs" / run_id).is_dir()
    assert counts(config, run_id) == before


# implement-review's hook

steps = flow_module("steps")
review_flow = flow_module("flow")
EX = LocalExecutor()


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "project"
    repo.mkdir()
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@t"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    (repo / "README.md").write_text("hello\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "base"], check=True)
    return repo


def hook_ctx(config):
    return FlowContext(run_id="r1", run_dir=config.home / "runs" / "r1", args=None, config=config)


def test_implement_review_hook_removes_a_dirty_worktree_and_keeps_the_branch(config, project):
    worktree = project / ".worktrees" / "r1"
    steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    (worktree / "README.md").write_text("edited\n")
    (worktree / "new.txt").write_text("untracked\n")

    review_flow.delete(hook_ctx(config), {"project": str(project), "worktree": str(worktree)})

    assert not worktree.exists()
    assert "worktree" not in run_git(EX, project, "worktree", "list").stdout.split("\n", 1)[1]
    assert "floop/K-1" in run_git(EX, project, "branch", "--list", "floop/K-1").stdout


def project_snapshot(project):
    """The branches, worktrees and working-tree changes of a project, to compare before/after."""
    return [
        run_git(EX, project, *args).stdout
        for args in (
            ["for-each-ref", "--format=%(refname) %(objectname)"],
            ["worktree", "list", "--porcelain"],
            ["status", "--porcelain", "--untracked-files=all"],
        )
    ]


@pytest.mark.parametrize(
    "state",
    [
        lambda project: {},
        lambda project: {"project": str(project)},
        lambda project: {"project": str(project), "worktree": str(project / ".worktrees/r1")},
        lambda project: {"project": "/nowhere", "worktree": "/nowhere/wt"},
    ],
    ids=["empty", "no-worktree", "missing-worktree", "missing-project"],
)
def test_implement_review_hook_does_nothing_without_a_worktree(config, project, state):
    # Another run's worktree and branch, and an uncommitted edit: none of it may change.
    steps.create_worktree(EX, project, project / ".worktrees" / "r0", "floop/K-0", "main")
    (project / ".worktrees" / "r0" / "wip.txt").write_text("other run\n")
    (project / "README.md").write_text("local edit\n")
    before = project_snapshot(project)
    assert "floop/K-0" in before[0] and "wip.txt" not in before[2]

    review_flow.delete(hook_ctx(config), state(project))

    assert project_snapshot(project) == before
    assert (project / ".worktrees" / "r0" / "wip.txt").read_text() == "other run\n"
    assert (project / "README.md").read_text() == "local edit\n"


def test_implement_review_hook_raises_when_the_worktree_cannot_be_removed(config, project):
    worktree = project / ".worktrees" / "r1"
    steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    run_git(EX, project, "worktree", "lock", str(worktree))

    with pytest.raises(GitError, match="locked"):
        review_flow.delete(hook_ctx(config), {"project": str(project), "worktree": str(worktree)})
    assert worktree.exists()


def finish_toy(ff):
    run_id = re.search(r"^run (\S+)", ff("run", "toy").stdout, re.M).group(1)
    ff("respond", run_id, "--set", "decision=approve")
    return run_id


def age(config, run_id, days):
    conn = sqlite3.connect(config.home / "factory.db")
    conn.execute(
        "UPDATE runs SET updated_at = ? WHERE id = ?", (time.time() - days * 86400, run_id)
    )
    conn.commit()
    conn.close()


def test_delete_by_age_removes_the_selected_runs_and_keeps_the_others(config, ff):
    old_a, old_b, recent = finish_toy(ff), finish_toy(ff), finish_toy(ff)
    _, waiting = start_toy(config)
    for run_id in (old_a, old_b, waiting):
        age(config, run_id, 40)
    kept = {r: counts(config, r) for r in (recent, waiting)}

    result = ff("delete", "--older-than", "30d", "--yes")

    assert "2 run(s) to delete" in result.stdout and "deleted 2 run(s)" in result.stdout
    for run_id in (old_a, old_b):
        assert set(counts(config, run_id).values()) == {0}
        assert not (config.home / "runs" / run_id).exists()
    for run_id, before in kept.items():
        assert counts(config, run_id) == before
        assert (config.home / "runs" / run_id).is_dir()


def test_delete_by_age_skips_a_run_whose_flow_cannot_load(config, ff, tmp_path):
    broken, fine = finish_toy(ff), finish_toy(ff)
    for run_id in (broken, fine):
        age(config, run_id, 40)
    conn = sqlite3.connect(config.home / "factory.db")
    conn.execute("UPDATE runs SET flow_dir = ? WHERE id = ?", (str(tmp_path / "gone"), broken))
    conn.commit()
    conn.close()

    result = ff("delete", "--older-than", "30d", "--yes", check=False)

    assert result.returncode == 1
    assert f"skipped {broken}: cannot load flow toy" in result.stderr
    assert "use --force" in result.stderr
    assert "deleted 1 run(s)" in result.stdout
    assert set(counts(config, fine).values()) == {0}
    assert counts(config, broken)["runs"] == 1
    assert (config.home / "runs" / broken).is_dir()


def test_sandboxes_for_delete_without_sbx_is_empty_and_never_calls_sbx(config, monkeypatch):
    _, run_id = start_toy(config)
    conn = db.open_db(config.home / "factory.db")
    db.record_sandbox(conn, run_id, "floop-toy-sandbox")
    # Any call to the sbx CLI would fail: nothing is on the PATH.
    monkeypatch.setenv("PATH", "")
    try:
        assert sandboxes_for_delete(config, conn, [run_id]) == []
    finally:
        conn.close()
