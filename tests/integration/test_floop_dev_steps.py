# ABOUTME: Integration tests for the floop-dev deterministic steps on a real temp git repo
# ABOUTME: through the local executor: worktree, tests, per-round commits, diff and cleanup.
import subprocess
import time
from typing import TypedDict

import pytest
from langgraph.graph import END, START, StateGraph

from floop import db
from floop.agents.runner import AgentRunner, Session
from floop.command_log import CommandLog
from floop.config import Config, load_config
from floop.context import FlowContext
from floop.discovery import load_flow
from floop.executor import ExecutorTimeout, LocalExecutor
from floop.git import run_git

from ..conftest import DEV
from ..flow_support import flow_module

pytestmark = pytest.mark.integration

steps = flow_module("steps", "floop_dev")
github = flow_module("github", "floop_dev")
schemas = flow_module("schemas", "floop_dev")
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


def head(repo):
    return run_git(EX, repo, "rev-parse", "HEAD").stdout.strip()


def test_create_worktree_on_a_new_branch(project):
    worktree = project / ".worktrees" / "run-1"
    base = steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    assert base == head(project)
    assert (worktree / "README.md").read_text() == "hello\n"
    assert run_git(EX, worktree, "branch", "--show-current").stdout.strip() == "floop/K-1"
    # The main checkout stays clean: the worktree folder is excluded.
    assert run_git(EX, project, "status", "--porcelain").stdout == ""


def test_create_worktree_again_reuses_it(project):
    worktree = project / ".worktrees" / "run-1"
    first = steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    (worktree / "new.txt").write_text("x")
    assert steps.create_worktree(EX, project, worktree, "floop/K-1", "main") == first
    assert (worktree / "new.txt").exists()


def test_run_tests_reports_pass_and_output(project):
    passed, output = steps.run_tests(EX, project, "echo ok; echo warn >&2")
    assert passed
    assert "ok" in output and "warn" in output and "exit code: 0" in output
    passed, output = steps.run_tests(EX, project, "exit 4")
    assert not passed and "exit code: 4" in output


def test_commit_round_commits_changes_once(project):
    worktree = project / ".worktrees" / "run-1"
    base = steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    (worktree / "a.txt").write_text("a")
    sha = steps.commit_round(EX, worktree, "K-1: round 1", base)
    assert sha == head(worktree)
    assert run_git(EX, worktree, "log", "-1", "--format=%s").stdout.strip() == "K-1: round 1"
    # Rerunning the step (after a crash) finds the commit instead of making another.
    assert steps.commit_round(EX, worktree, "K-1: round 1", base) == sha


def test_commit_round_without_changes_makes_no_commit(project):
    worktree = project / ".worktrees" / "run-1"
    base = steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    assert steps.commit_round(EX, worktree, "K-1: round 1", base) is None
    assert head(worktree) == base


def test_diff_since_base(project):
    worktree = project / ".worktrees" / "run-1"
    base = steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    (worktree / "README.md").write_text("hello\nworld\n")
    steps.commit_round(EX, worktree, "K-1: round 1", base)
    stat, patch = steps.diff_since(EX, worktree, base)
    assert "README.md" in stat and "1 file changed" in stat
    assert "+world" in patch


def test_remove_worktree_keeps_the_branch(project):
    worktree = project / ".worktrees" / "run-1"
    steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    assert steps.remove_worktree(EX, project, worktree)
    assert not worktree.exists()
    assert "floop/K-1" in run_git(EX, project, "branch", "--list", "floop/K-1").stdout


def test_remove_worktree_with_uncommitted_changes_keeps_it(project):
    worktree = project / ".worktrees" / "run-1"
    steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    (worktree / "dirty.txt").write_text("x")
    assert not steps.remove_worktree(EX, project, worktree)
    assert (worktree / "dirty.txt").exists()


def test_folder_that_is_not_the_worktree_is_refused(project):
    worktree = project / ".worktrees" / "run-1"
    worktree.mkdir(parents=True)
    with pytest.raises(steps.WorktreeError, match="not the worktree"):
        steps.create_worktree(EX, project, worktree, "floop/K-1", "main")


def test_worktree_on_another_branch_is_refused(project):
    worktree = project / ".worktrees" / "run-1"
    steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    with pytest.raises(steps.WorktreeError, match="floop/K-2"):
        steps.create_worktree(EX, project, worktree, "floop/K-2", "main")


def test_existing_branch_name_is_refused(project):
    run_git(EX, project, "branch", "floop/K-1")
    with pytest.raises(Exception, match="floop/K-1"):
        steps.create_worktree(EX, project, project / ".worktrees" / "run-1", "floop/K-1", "main")


def test_project_must_be_the_repository_top_level(project):
    sub = project / "sub"
    sub.mkdir()
    with pytest.raises(steps.WorktreeError, match="top level"):
        steps.create_worktree(EX, sub, sub / ".worktrees" / "run-1", "floop/K-1", "main")


def test_exclude_is_written_once(project):
    for n in (1, 2):
        steps.create_worktree(
            EX, project, project / ".worktrees" / f"run-{n}", f"floop/K-{n}", "main"
        )
    exclude = (project / ".git" / "info" / "exclude").read_text()
    assert exclude.count("/.worktrees/") == 1


def test_exclude_not_written_when_already_gitignored(project):
    (project / ".gitignore").write_text(".worktrees/\n")
    run_git(EX, project, "add", ".gitignore")
    run_git(EX, project, "commit", "-q", "-m", "ignore")
    steps.create_worktree(EX, project, project / ".worktrees" / "run-1", "floop/K-1", "main")
    assert "/.worktrees/" not in (project / ".git" / "info" / "exclude").read_text()


def test_exclude_is_appended_through_the_executor(project, tmp_path):
    home = tmp_path / "ff-home"
    (home / "runs" / "r1").mkdir(parents=True)
    log = CommandLog(Config(home=home, flow_paths=[], opener=None), "r1", home / "runs" / "r1")
    ex = LocalExecutor(commands=log)
    steps.create_worktree(ex, project, project / ".worktrees" / "run-1", "floop/K-1", "main")
    argvs = [row.argv for row in db.list_commands(db.open_db(home / "factory.db"), "r1")]
    assert any(argv[:2] == ["sh", "-c"] and argv[-1] == ".worktrees" for argv in argvs)


def test_a_symlinked_exclude_is_refused_and_its_target_untouched(project):
    target = project.parent / "victim"
    target.write_text("keep\n")
    exclude = project / ".git" / "info" / "exclude"
    exclude.unlink()
    exclude.symlink_to(target)
    with pytest.raises(steps.WorktreeError, match="symbolic link"):
        steps.create_worktree(EX, project, project / ".worktrees" / "run-1", "floop/K-1", "main")
    assert target.read_text() == "keep\n"


def test_diff_ignores_external_diff_from_repo_config(project):
    marker = project.parent / "ext-diff-ran"
    script = project.parent / "ext.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n")
    script.chmod(0o755)
    worktree = project / ".worktrees" / "run-1"
    base = steps.create_worktree(EX, project, worktree, "floop/K-1", "main")
    run_git(EX, project, "config", "diff.external", str(script))
    (worktree / "README.md").write_text("changed\n")
    steps.commit_round(EX, worktree, "K-1: round 1", base)
    _, patch = steps.diff_since(EX, worktree, base)
    assert "+changed" in patch
    assert not marker.exists()


def test_run_tests_times_out(project):
    with pytest.raises(ExecutorTimeout, match="timed out after 0.005 min"):
        steps.run_tests(EX, project, "sleep 5", timeout_s=0.3)


def test_run_tests_leaves_a_command_row_and_a_log(project, tmp_path):
    home = tmp_path / "ff-home"
    (home / "runs" / "r1").mkdir(parents=True)
    log = CommandLog(Config(home=home, flow_paths=[], opener=None), "r1", home / "runs" / "r1")
    steps.run_tests(LocalExecutor(commands=log), project, "echo test-output")
    (row,) = db.list_commands(db.open_db(home / "factory.db"), "r1")
    assert row.status == "done" and row.argv[:2] == ["sh", "-c"]
    assert "test-output" in (home / "runs" / "r1" / row.log).read_text()


def subjects(worktree, base):
    return run_git(EX, worktree, "log", "--format=%s", f"{base}..HEAD").stdout.splitlines()


@pytest.fixture
def two_rounds(project):
    worktree = project / ".worktrees" / "run-1"
    base = steps.create_worktree(EX, project, worktree, "floop/floop-7-x", "main")
    for round_, name in ((1, "a.txt"), (2, "b.txt")):
        (worktree / name).write_text(name)
        steps.commit_round(EX, worktree, f"floop-7: round {round_}", base)
    return worktree, base


def test_squash_makes_one_commit_with_the_message(two_rounds):
    worktree, base = two_rounds
    message = "floop-7: Fix the thing\n\nWhy and what.\n"
    sha, conflicts = steps.squash_onto(EX, worktree, "main", message)
    assert conflicts == []
    assert subjects(worktree, base) == ["floop-7: Fix the thing"]
    assert run_git(EX, worktree, "log", "-1", "--format=%B").stdout.strip() == message.strip()
    assert sha == head(worktree)
    assert (worktree / "a.txt").exists() and (worktree / "b.txt").exists()


def test_squash_again_keeps_the_commit(two_rounds):
    worktree, _ = two_rounds
    message = "floop-7: Fix the thing\n\nWhy.\n"
    first, _ = steps.squash_onto(EX, worktree, "main", message)
    assert steps.squash_onto(EX, worktree, "main", message) == (first, [])


def test_squash_without_changes_is_refused(project):
    worktree = project / ".worktrees" / "run-1"
    steps.create_worktree(EX, project, worktree, "floop/floop-7-x", "main")
    with pytest.raises(steps.WorktreeError, match="nothing to open a pull request for"):
        steps.squash_onto(EX, worktree, "main", "floop-7: Fix the thing\n\nWhy.\n")


def commit_on_main(project, name, text):
    (project / name).write_text(text)
    run_git(EX, project, "add", "-A")
    run_git(EX, project, "commit", "-q", "-m", f"main: {name}")


def test_squash_after_merging_a_newer_main_holds_only_the_run_change(two_rounds, project):
    worktree, base = two_rounds
    commit_on_main(project, "m.txt", "from main\n")
    run_git(EX, worktree, "merge", "-q", "--no-edit", "main")
    message = "floop-7: Fix the thing\n\nWhy.\n"
    sha, conflicts = steps.squash_onto(EX, worktree, "main", message)
    assert conflicts == []
    assert (
        run_git(EX, worktree, "rev-parse", "HEAD^").stdout
        == run_git(EX, worktree, "rev-parse", "main").stdout
    )
    changed = run_git(EX, worktree, "diff", "--name-only", "main", "HEAD").stdout.split()
    assert sorted(changed) == ["a.txt", "b.txt"]
    assert sha == head(worktree)


def test_current_base_follows_a_merge_of_main(two_rounds, project):
    worktree, base = two_rounds
    commit_on_main(project, "m.txt", "from main\n")
    run_git(EX, worktree, "merge", "-q", "--no-edit", "main")
    new_base = steps.current_base(EX, worktree, "main", base)
    assert new_base == run_git(EX, worktree, "rev-parse", "main").stdout.strip()
    stat, _ = steps.diff_since(EX, worktree, new_base)
    assert "a.txt" in stat and "b.txt" in stat and "m.txt" not in stat


def test_current_base_without_the_ref_gives_the_fallback(two_rounds):
    worktree, base = two_rounds
    assert steps.current_base(EX, worktree, "origin/nope", base) == base


def test_squash_with_conflicts_returns_the_files_and_changes_nothing(two_rounds, project):
    worktree, _ = two_rounds
    commit_on_main(project, "a.txt", "other\n")
    before = head(worktree)
    sha, conflicts = steps.squash_onto(EX, worktree, "main", "floop-7: Fix the thing\n\nWhy.\n")
    assert sha is None and conflicts == ["a.txt"]
    assert head(worktree) == before
    assert (worktree / "a.txt").read_text() == "a.txt"
    assert run_git(EX, worktree, "status", "--porcelain").stdout == ""


PR_DATA = """# Fix the thing

## Plan summary

The cache key ignores the model name, so two models share an entry.

## Unresolved findings

- F7 [open, blocking] The key is not tested for an empty model name.
"""


class Box(TypedDict, total=False):
    done: bool


def test_pr_writer_writes_a_description_from_the_data(ff_home, tmp_path):
    config_file = ff_home / "config.toml"
    config_file.write_text(config_file.read_text().replace('model_override = "haiku"\n', ""))
    run_dir = ff_home / "runs" / "pr-1"
    run_dir.mkdir(parents=True)
    conn = db.open_db(ff_home / "factory.db")
    now = time.time()
    db.create_run(
        conn, db.RunRow("pr-1", "t", tmp_path, "h", "{}", "running", None, None, now, now, None)
    )
    work = tmp_path / "work"
    work.mkdir()
    runner = AgentRunner(load_config(ff_home), "pr-1", run_dir, DEV / "floop_dev")
    box = {}

    def write(state: Box) -> Box:
        box["result"] = runner.run(
            "pr_writer",
            "prompts/pr_writer.md",
            {"data": PR_DATA},
            work,
            Session.new(),
            schemas.PrDescription,
            round=1,
        )
        return {"done": True}

    graph = StateGraph(Box)
    graph.add_node("pr_write", write)
    graph.add_edge(START, "pr_write")
    graph.add_edge("pr_write", END)
    graph.compile().invoke({})
    description = box["result"].output.description
    assert description.strip()
    assert "Closes" not in description
    assert "F7" in description  # the agent saw the data
    assert github.pr_body(description, 39).endswith("\n\nCloses #39\n")


def test_pr_nodes_run_between_push_and_cleanup():
    graph = load_flow("floop-dev", DEV / "floop_dev").build(FlowContext(None, None, None))
    edges = {(e.source, e.target) for e in graph.compile().get_graph().edges}
    chain = ["push", "pr_write", "open_pr", "comment_issue", "cleanup"]
    assert all(pair in edges for pair in zip(chain, chain[1:], strict=False))
