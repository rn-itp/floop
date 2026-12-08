# ABOUTME: Integration tests for ctx.host_tool with real processes: allow list, recording, git
# ABOUTME: hooks and fsmonitor off, no relative PATH entries, kill on sleep and timeout.
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from floop import db, stopping
from floop.config import Config, ProjectSettings
from floop.context import FlowContext
from floop.executor import ExecutorError, ExecutorTimeout

from ..conftest import gone, wait_for

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def fresh_stopping():
    stopping.reset()
    yield
    stopping.reset()


@pytest.fixture
def ctx(tmp_path):
    home = tmp_path / "ff-home"
    run_dir = home / "runs" / "r1"
    run_dir.mkdir(parents=True)
    config = Config(home=home, flow_paths=[], opener=None, host_tools=("git", "sh", "sleep"))
    work = tmp_path / "work"
    work.mkdir()
    return FlowContext("r1", run_dir, None, config=config), work, home / "factory.db"


def rows(db_path):
    return db.list_commands(db.open_db(db_path), "r1")


def test_a_listed_tool_runs_and_is_recorded_as_host(ctx):
    context, work, db_path = ctx
    done = context.host_tool(["git", "--version"], cwd=work)
    assert done.returncode == 0 and done.stdout.startswith("git version")
    (row,) = rows(db_path)
    assert row.where == "host" and row.argv == ["git", "--version"] and row.status == "done"
    assert "git version" in (context.run_dir / row.log).read_text()


def test_stdin_and_nonzero_exit_are_returned(ctx):
    context, work, _ = ctx
    done = context.host_tool(["sh", "-c", "cat; exit 4"], cwd=work, stdin="hi")
    assert (done.returncode, done.stdout) == (4, "hi")


def test_an_unlisted_tool_is_refused_and_records_nothing(ctx):
    context, work, db_path = ctx
    with pytest.raises(ExecutorError, match="`curl` is not a host tool"):
        context.host_tool(["curl", "--version"], cwd=work)
    assert rows(db_path) == []


def test_no_hook_or_fsmonitor_runs_for_a_git_started_by_a_host_tool(ctx):
    context, work, _ = ctx
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    marker = work / "marker"
    hook = work / ".git" / "hooks" / "post-commit"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    fsm = work / "fsm.sh"
    fsm.write_text(f"#!/bin/sh\ntouch {work / 'fsm-marker'}\n")
    fsm.chmod(0o755)
    subprocess.run(["git", "config", "core.fsmonitor", str(fsm)], cwd=work, check=True)
    (work / "f").write_text("x")
    for argv in (["git", "add", "f"], ["git", "commit", "-q", "-m", "m"]):
        assert context.host_tool(argv, cwd=work, env=env).returncode == 0
    assert not marker.exists() and not (work / "fsm-marker").exists()


def test_a_git_started_by_a_host_tool_does_not_sign(ctx):
    context, work, _ = ctx
    gpg = work.parent / "bad-gpg.sh"
    gpg.write_text("#!/bin/sh\nexit 1\n")
    gpg.chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    for key, value in (("commit.gpgsign", "true"), ("gpg.program", str(gpg))):
        subprocess.run(["git", "config", key, value], cwd=work, check=True)
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    (work / "f").write_text("x")
    for argv in (["git", "add", "f"], ["git", "commit", "-q", "-m", "m"]):
        assert context.host_tool(argv, cwd=work, env=env).returncode == 0


def test_an_executable_in_cwd_is_not_run_even_with_dot_on_path(ctx, monkeypatch):
    context, work, _ = ctx
    fake = work / "git"
    fake.write_text(f"#!/bin/sh\ntouch {work / 'ran'}\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f".:{os.environ['PATH']}")
    done = context.host_tool(["git", "--version"], cwd=work)
    assert done.stdout.startswith("git version") and not (work / "ran").exists()


def fake_git(folder, marker):
    folder.mkdir(parents=True)
    fake = folder / "git"
    fake.write_text(f"#!/bin/sh\ntouch {marker}\n")
    fake.chmod(0o755)


def test_an_absolute_path_entry_inside_cwd_or_a_project_is_skipped(ctx, monkeypatch, tmp_path):
    context, work, _ = ctx
    project = tmp_path / "project"
    fake_git(work / "bin", tmp_path / "ran-cwd")
    fake_git(project / "node_modules" / ".bin", tmp_path / "ran-project")
    config = Config(
        home=context.config.home,
        flow_paths=[],
        opener=None,
        host_tools=("git",),
        projects={project: ProjectSettings()},
    )
    context = FlowContext("r1", context.run_dir, None, config=config)
    path = f"{work / 'bin'}:{project / 'node_modules' / '.bin'}:{os.environ['PATH']}"
    monkeypatch.setenv("PATH", path)
    done = context.host_tool(["git", "--version"], cwd=work)
    assert done.stdout.startswith("git version")
    assert not (tmp_path / "ran-cwd").exists() and not (tmp_path / "ran-project").exists()


def test_a_missing_tool_is_an_error(ctx, monkeypatch):
    context, work, _ = ctx
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(ExecutorError, match="not found"):
        context.host_tool(["git", "--version"], cwd=work)


def test_a_sleep_kills_the_tool_and_marks_it_interrupted(ctx):
    context, work, db_path = ctx
    pidfile = work / "pid"
    outcome = {}

    def run():
        try:
            context.host_tool(["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"], cwd=work)
        except BaseException as exc:
            outcome["raised"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    deadline = time.monotonic() + 5
    while not pidfile.exists() or not pidfile.read_text().strip():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    stopping.stop_all()
    thread.join(10)
    assert isinstance(outcome["raised"], stopping.RunStopping)
    wait_for(lambda: gone(int(pidfile.read_text())), 5)
    assert rows(db_path)[0].status == "interrupted"


def test_a_timeout_kills_the_group_and_is_recorded(ctx):
    context, work, db_path = ctx
    pidfile = work / "pid"
    with pytest.raises(ExecutorTimeout):
        context.host_tool(
            ["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"], cwd=work, timeout=0.5
        )
    wait_for(lambda: gone(int(pidfile.read_text())), 5)
    assert rows(db_path)[0].status == "timed out"


def test_cwd_must_be_an_existing_absolute_folder(ctx):
    context, work, _ = ctx
    with pytest.raises(ExecutorError, match="cwd"):
        context.host_tool(["git", "--version"], cwd=work / "nope")


def test_unavailable_outside_a_run():
    with pytest.raises(ValueError, match="only available during a run"):
        FlowContext(None, None, None).host_tool(["git"], cwd=Path("/"))


def test_project_env_is_not_added_to_a_host_tool(ctx):
    context, work, _ = ctx
    config = Config(
        home=context.config.home,
        flow_paths=[],
        opener=None,
        host_tools=("sh",),
        projects={work: ProjectSettings(env={"PROJ": "secret"})},
    )
    context = FlowContext("r1", context.run_dir, None, config=config)
    assert config.env_for(work) == {"PROJ": "secret"}
    done = context.host_tool(["sh", "-c", 'echo "[$PROJ]"'], cwd=work)
    assert done.stdout == "[]\n"
