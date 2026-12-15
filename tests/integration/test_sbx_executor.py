# ABOUTME: Integration tests for the sbx executor on real Docker Sandboxes: sandbox creation and
# ABOUTME: reuse, run/spawn, kills that reach inside the sandbox, staging, and what a sandbox sees.
import dataclasses
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from floop import db, deletion, sbx
from floop.command_log import CommandLog
from floop.config import Config, IsolationProfile, ProjectSettings
from floop.executor import ExecutorError, ExecutorTimeout, executor_for, kill_leftover
from floop.git import run_git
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
        Path.home() / ".floop",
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
    # The floop process dies: its `sbx exec` goes, the command inside stays.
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
    assert staged.parent == Path("/home/agent/floop-call")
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
    name, rw.name = rw.name, "floop-no-such-sandbox-x"
    try:
        with pytest.raises(ExecutorError, match="could not run true in floop-no-such-sandbox-x"):
            rw.run(["true"], cwd=project)
    finally:
        rw.name = name


def test_a_failing_kill_reports_false_instead_of_raising():
    # It runs while another error or Ctrl-C is on its way up; it must not replace it.
    assert sbx.kill_tagged("floop-no-such-sandbox-x", "t") is False


def test_a_failing_kill_of_a_leftover_is_reported_on_stderr(capsys):
    kill_leftover({"executor": "sbx", "sandbox": "floop-no-such-sandbox-x", "tag": "t-1"})
    err = capsys.readouterr().err
    assert "could not kill" in err and "floop-no-such-sandbox-x" in err


def test_git_folder_cannot_be_moved_away_and_a_commondir_stops_the_next_call(config, project, rw):
    moved = rw.run(["sh", "-c", "mv .git .git-moved"], cwd=project)
    assert moved.returncode != 0 and "busy" in moved.stderr
    assert (project / ".git").is_dir() and not (project / ".git-moved").exists()
    # git's own files in .git stay writable, commondir included: the next call checks for it.
    planted = rw.run(["sh", "-c", "echo /elsewhere > .git/commondir"], cwd=project)
    assert planted.returncode == 0, planted.stderr
    try:
        with pytest.raises(ExecutorError, match=r"\.git/commondir"):
            executor_for(config, "rw", project).ensure_ready()
    finally:
        (project / ".git" / "commondir").unlink()


def test_every_floop_folder_in_the_workspace_is_mounted_read_only(config, root):
    project = root / "with-flows"
    (project / ".floop" / "flows" / "toy").mkdir(parents=True)
    (project / ".floop" / "flows" / "toy" / "flow.py").write_text("# the host runs this\n")
    (project / ".floop" / "choices.toml").write_text("# personal choices\n")
    subprocess.run(["git", "-C", str(project), "init", "-q"], check=True)
    ex = executor_for(config, "rw", project)
    plain = project.parent / "plain"
    plain.mkdir()
    assert ex.name != executor_for(config, "rw", plain).name
    ex.ensure_ready()
    for command in (
        "echo evil >> .floop/flows/toy/flow.py",
        "touch .floop/choices.toml",
        "mkdir .floop/flows/evil",
    ):
        result = ex.run(["sh", "-c", command], cwd=project)
        assert result.returncode != 0, command
        assert "Read-only file system" in result.stderr, command
    assert (
        project / ".floop" / "flows" / "toy" / "flow.py"
    ).read_text() == "# the host runs this\n"
    assert not (project / ".floop" / "flows" / "evil").exists()
    assert ex.run(["touch", "other.txt"], cwd=project).returncode == 0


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
        'opener = "true"\nmin_executor = "sbx"\n[isolation.rw]\nexecutor = "sbx"\n'
    )
    deleted = subprocess.run(
        [sys.executable, "-m", "floop.cli", "delete", "r-del", "--force", "--yes"],
        env={**os.environ, "FLOOP_HOME": str(config.home)},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
    )
    assert deleted.returncode == 0, deleted.stderr
    assert f"sandbox {ex.sandbox} removed" in deleted.stdout.splitlines()
    assert not ex.scratch.exists()
    assert ex.sandbox not in sbx_names()


def test_output_reaches_the_command_log_while_the_command_runs(config, project, root):
    run_dir = root / "ff-home" / "runs" / "live"
    run_dir.mkdir(parents=True)
    ex = executor_for(config, "rw", project, CommandLog(config, "live", run_dir))
    ex.ensure_ready()
    before = len(db.list_commands(db.open_db(config.home / "factory.db"), "live"))
    result = {}
    runner = threading.Thread(
        target=lambda: result.update(
            done=ex.run(["sh", "-c", "echo one; sleep 3; echo two >&2"], cwd=project)
        )
    )
    runner.start()
    rows = []
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        rows = db.list_commands(db.open_db(config.home / "factory.db"), "live")[before:]
        if (
            rows
            and (run_dir / rows[0].log).exists()
            and "one" in (run_dir / rows[0].log).read_text()
        ):
            break
        time.sleep(0.1)
    assert rows and (run_dir / rows[0].log).read_text() == "one\n"
    assert rows[0].status == "running"
    runner.join()
    (row,) = db.list_commands(db.open_db(config.home / "factory.db"), "live")[before:]
    assert (row.status, row.exit_code) == ("done", 0)
    # The caller's command, not the `sbx exec` wrapper around it.
    assert row.argv == ["sh", "-c", "echo one; sleep 3; echo two >&2"]
    assert (run_dir / row.log).read_text() == "one\ntwo\n"
    assert (result["done"].stdout, result["done"].stderr) == ("one\n", "two\n")


def test_a_fresh_sandbox_records_its_creation_and_setup_commands(config, root):
    fresh = root / "fresh-project"
    fresh.mkdir()
    subprocess.run(["git", "-C", str(fresh), "init", "-q"], check=True)
    run_dir = root / "ff-home" / "runs" / "fresh"
    run_dir.mkdir(parents=True)
    sbx._READY.clear()
    ex = executor_for(config, "rw", fresh, CommandLog(config, "fresh", run_dir))
    ex.ensure_ready()
    rows = db.list_commands(db.open_db(config.home / "factory.db"), "fresh")
    assert rows[0].argv[:2] == ["sbx", "create"] and rows[0].status == "done"
    assert (run_dir / rows[0].log).exists()
    assert ["sbx", "exec", ex.name, "git", "config", "--global", "user.name", "FF Test"] in [
        r.argv for r in rows
    ]
    assert not any(r.argv[:2] in (["sbx", "ls"], ["sbx", "secret"]) for r in rows)
