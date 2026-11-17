# ABOUTME: Integration tests for the sbx executor on real Docker Sandboxes: sandbox creation and
# ABOUTME: reuse, run/spawn, kills that reach inside the sandbox, staging, and what a sandbox sees.
import dataclasses
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from flow_factory import db, deletion, sbx
from flow_factory.config import Config, IsolationProfile, ProjectSettings
from flow_factory.executor import ExecutorError, ExecutorTimeout, executor_for, kill_leftover
from flow_factory.git import run_git
from tests.sbx_support import in_sandbox, remove_sandboxes_mounting

pytestmark = [pytest.mark.integration, pytest.mark.sbx]


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("sbx").resolve()
    # The host's user git config, as the sandbox identity is read from it (not from the repo).
    (root / "gitconfig").write_text("[user]\n\tname = FF Test\n\temail = ff@test\n")
    with pytest.MonkeyPatch.context() as env:
        env.setenv("GIT_CONFIG_GLOBAL", str(root / "gitconfig"))
        yield root
    remove_sandboxes_mounting(root)


@pytest.fixture(scope="module")
def config(root) -> Config:
    return Config(
        home=root / "ff-home",
        flow_paths=[],
        opener=None,
        isolation={
            "rw": IsolationProfile(executor="sbx"),
            "ro": IsolationProfile(executor="sbx", mount="readonly"),
        },
        min_executor="sbx",
    )


@pytest.fixture(scope="module")
def project(root) -> Path:
    project = root / "project"
    project.mkdir()
    (project / "a.txt").write_text("in the project\n")
    subprocess.run(["git", "-C", str(project), "init", "-q"], check=True)
    # An agent can write the repo's config; the sandbox identity must not come from there.
    subprocess.run(["git", "-C", str(project), "config", "user.name", "Agent"], check=True)
    (root / "outside").mkdir()
    (root / "outside" / "secret.txt").write_text("outside the project\n")
    return project


@pytest.fixture(scope="module")
def rw(config, project):
    ex = executor_for(config, "rw", project)
    ex.ensure_ready()
    return ex


def sbx_names() -> list[str]:
    listed = subprocess.run(
        ["sbx", "ls", "--json"],
        capture_output=True,
        text=True,
        check=True,
        stdin=subprocess.DEVNULL,
    )
    return [s["name"] for s in json.loads(listed.stdout)]


def still_running(sandbox: str, marker: str) -> bool:
    return in_sandbox(sandbox, "pgrep", "-f", marker).returncode == 0


def test_sandbox_is_created_once_with_the_workspace_at_its_own_path(config, project, rw):
    sbx._READY.clear()
    again = executor_for(config, "rw", project)
    again.ensure_ready()  # finds the existing sandbox and accepts its mounts
    assert again.name == rw.name
    done = rw.run(["sh", "-c", "pwd; cat a.txt; echo $HOME; id -un"], cwd=project)
    assert done.stdout.splitlines() == [str(project), "in the project", "/home/agent", "agent"]


def test_git_hooks_and_config_are_read_only_but_git_work_is_not(rw, project):
    config_before = (project / ".git" / "config").read_bytes()
    hook = rw.run(["sh", "-c", "echo x > .git/hooks/post-checkout"], cwd=project)
    fsmonitor = rw.run(["git", "config", "core.fsmonitor", "x"], cwd=project)
    append = rw.run(["sh", "-c", "echo '[core]' >> .git/config"], cwd=project)
    assert hook.returncode != 0
    assert fsmonitor.returncode != 0
    assert append.returncode != 0
    assert not (project / ".git" / "hooks" / "post-checkout").exists()
    committed = rw.run(
        [
            "sh",
            "-c",
            "echo p > protected.txt && git add protected.txt && git commit -q -m protected",
        ],
        cwd=project,
    )
    assert committed.returncode == 0, committed.stderr
    assert (project / ".git" / "config").read_bytes() == config_before


def test_run_passes_env_stdin_stderr_and_exit_codes(rw, project):
    done = rw.run(
        ["sh", "-c", 'cat; echo "$FF_X"; echo err >&2; exit 3'], project, {"FF_X": "y"}, "in\n"
    )
    assert (done.returncode, done.stdout, done.stderr) == (3, "in\ny\n", "err\n")


def test_run_sees_the_project_env_and_the_call_env_wins(config, project, rw):
    with_env = dataclasses.replace(
        config, projects={project: ProjectSettings(env={"PROJ_P": "project", "PROJ_Q": "project"})}
    )
    ex = executor_for(with_env, "rw", project)
    assert ex.name == rw.name  # env is per command, not per sandbox
    ex.ensure_ready()
    done = ex.run(["sh", "-c", 'echo "$PROJ_P $PROJ_Q"'], cwd=project, env={"PROJ_Q": "call"})
    assert done.stdout == "project call\n"


def test_files_outside_the_workspace_do_not_exist_in_the_sandbox(rw, project, root):
    for path in (
        root / "outside" / "secret.txt",
        Path.home() / ".ssh",
        Path.home() / ".flow-factory",
    ):
        done = rw.run(["ls", str(path)], cwd=project)
        assert done.returncode != 0 and "No such file" in done.stderr, path


def test_cwd_outside_the_workspace_refused(rw, root):
    with pytest.raises(ExecutorError, match="outside the workspace"):
        rw.run(["true"], cwd=root)


def test_timeout_kills_the_command_inside_the_sandbox(rw, project):
    with pytest.raises(ExecutorTimeout, match="sh timed out"):
        rw.run(["sh", "-c", "sleep 3071 & sleep 3072"], cwd=project, timeout=3)
    assert not still_running(rw.name, "sleep 307[12]")


def test_kill_stops_a_spawned_command_inside_the_sandbox(rw, project, root):
    with rw.spawn(["sh", "-c", "sleep 3073 & sleep 3074"], project, root / "err") as proc:
        deadline = time.time() + 30
        while not still_running(rw.name, "sleep 3074"):
            assert time.time() < deadline
            time.sleep(0.5)
        rw.kill(proc)
    assert not still_running(rw.name, "sleep 307[34]")


def test_leftover_of_a_dead_host_process_is_killed_by_its_ref(rw, project, root):
    proc = rw.spawn(["sh", "-c", "sleep 3075 & sleep 3076"], project, root / "err")
    deadline = time.time() + 30
    while not still_running(rw.name, "sleep 3076"):
        assert time.time() < deadline
        time.sleep(0.5)
    ref = rw.kill_ref(proc)
    # The flow-factory process dies: its `sbx exec` goes, the command inside stays.
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    proc.stdout.close()
    time.sleep(1)
    assert still_running(rw.name, "sleep 3076")
    kill_leftover(ref)
    assert not still_running(rw.name, "sleep 307[56]")


def test_spawn_streams_stdout_from_a_stdin_file(rw, project, root):
    (root / "in.txt").write_text("from stdin\n")
    with rw.spawn(["cat"], project, root / "err", stdin_path=root / "in.txt") as proc:
        assert proc.stdout.read() == "from stdin\n"


def test_stage_copies_a_folder_outside_the_workspace(rw, project, root):
    folder = root / "gen-1"
    (folder / "plugin").mkdir(parents=True)
    (folder / "settings.json").write_text("{}")
    (folder / "plugin" / "SKILL.md").write_text("skill")
    staged = rw.stage(folder, "run-001-call")
    assert staged.parent == Path("/home/agent/ff-call")
    assert staged.name.startswith("run-001-call-")
    # Never a folder an agent could have created ahead of time.
    assert rw.stage(folder, "run-001-call") != staged
    done = rw.run(
        ["cat", str(staged / "settings.json"), str(staged / "plugin" / "SKILL.md")], project
    )
    assert done.stdout == "{}skill"


def test_sandbox_gets_the_hosts_user_git_identity(rw, project):
    assert in_sandbox(rw.name, "git", "config", "--global", "user.name").stdout == "FF Test\n"
    assert in_sandbox(rw.name, "git", "config", "--global", "user.email").stdout == "ff@test\n"
    run_git(rw, project, "add", "a.txt")
    run_git(rw, project, "commit", "-q", "-m", "first")
    assert run_git(rw, project, "log", "-1", "--format=%s %ae").stdout == "first ff@test\n"


def test_identity_is_synced_into_an_existing_sandbox(config, project, rw, root):
    (root / "gitconfig").write_text("[user]\n\tname = FF Renamed\n\temail = ff@test\n")
    try:
        sbx._READY.clear()
        executor_for(config, "rw", project).ensure_ready()
        assert (
            in_sandbox(rw.name, "git", "config", "--global", "user.name").stdout == "FF Renamed\n"
        )
    finally:
        (root / "gitconfig").write_text("[user]\n\tname = FF Test\n\temail = ff@test\n")


def test_stock_image_without_a_project_template(rw, project):
    # No [project] table: the stock image, Python and uv but no Java.
    assert rw.template is None
    assert rw.run(["uv", "--version"], cwd=project).returncode == 0
    assert rw.run(["sh", "-c", "command -v java"], cwd=project).returncode != 0


def test_readonly_profile_can_read_but_not_write(config, project):
    ro = executor_for(config, "ro", project)
    ro.ensure_ready()
    assert ro.name != executor_for(config, "rw", project).name
    assert ro.run(["cat", "a.txt"], cwd=project).stdout == "in the project\n"
    done = ro.run(["touch", "new.txt"], cwd=project)
    assert done.returncode != 0 and "Read-only file system" in done.stderr
    assert not (project / "new.txt").exists()


def test_existing_sandbox_with_other_mounts_refused(config, project, rw):
    sbx._READY.clear()
    # A sandbox of this name exists, but this profile would mount the project read-only.
    wrong = sbx.SbxExecutor(
        config, "rw", IsolationProfile(executor="sbx", mount="readonly"), project
    )
    wrong.name = rw.name
    with pytest.raises(ExecutorError, match=f"exists with other mounts.*sbx rm {rw.name}"):
        wrong.ensure_ready()


def test_sbx_failure_is_an_executor_error(rw, project):
    name, rw.name = rw.name, "ff-no-such-sandbox-x"
    try:
        with pytest.raises(ExecutorError, match="could not run true in ff-no-such-sandbox-x"):
            rw.run(["true"], cwd=project)
    finally:
        rw.name = name


def test_a_failing_kill_reports_false_instead_of_raising():
    # It runs while another error or Ctrl-C is on its way up; it must not replace it.
    assert sbx.kill_tagged("ff-no-such-sandbox-x", "t") is False


def test_deleting_a_run_removes_its_unused_sandbox_and_scratch_folder_only(config, root):
    project = root / "removable"
    project.mkdir()
    (project / "a.txt").write_text("x\n")
    ex = executor_for(config, "rw", project)
    ex.ensure_ready()
    conn = db.open_db(config.home / "factory.db")
    run = db.RunRow("r-del", "toy", project, "h", "{}", "done", None, None, 1.0, 1.0, None)
    db.create_run(conn, run)
    db.record_sandbox(conn, "r-del", ex.sandbox)
    conn.close()
    # The same sandbox seen from another factory home: no scratch folder there, not owned.
    other = dataclasses.replace(config, home=root / "other-home")
    assert ex.sandbox in deletion.owned_sandboxes(config)
    assert deletion.owned_sandboxes(other) == []

    (config.home / "config.toml").write_text(
        'flow_paths = []\nopener = "true"\nmin_executor = "sbx"\n[isolation.rw]\nexecutor = "sbx"\n'
    )
    deleted = subprocess.run(
        [sys.executable, "-m", "flow_factory.cli", "delete", "r-del", "--force", "--yes"],
        env={**os.environ, "FLOW_FACTORY_HOME": str(config.home)},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
    )
    assert deleted.returncode == 0, deleted.stderr
    assert f"sandbox {ex.sandbox} removed" in deleted.stdout.splitlines()
    assert not ex.scratch.exists()
    assert ex.sandbox not in sbx_names()
