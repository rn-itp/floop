# ABOUTME: Integration tests for host_push with real git: it pushes from <project>/.git only,
# ABOUTME: refuses a planted commondir, and planted remotes, ssh commands and helpers never run.
import os
import subprocess

import pytest

from floop.config import Config
from floop.context import FlowContext
from floop.git import GitError, host_fetch, host_push, push_config
from tests.git_https_server import https_git_server

pytestmark = pytest.mark.integration

ID = ["-c", "user.name=t", "-c", "user.email=t@t"]


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """A project with one commit and a worktree on branch `b`; a throwaway global config."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "global"))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")  # a proxy in the environment would log the try
    (tmp_path / "global").write_text("")
    project = tmp_path / "project"
    subprocess.run(["git", "init", "-q", "-b", "main", str(project)], check=True)
    git(project, *ID, "commit", "-q", "--allow-empty", "-m", "one")
    git(project, "worktree", "add", "-q", "-b", "b", str(project / ".worktrees" / "w"))
    git(project, "remote", "add", "origin", "https://127.0.0.1:1/x.git")
    home = tmp_path / "home"
    (home / "runs" / "r1").mkdir(parents=True)
    config = Config(home=home, flow_paths=[], opener=None, host_tools=("git",))
    return FlowContext("r1", home / "runs" / "r1", None, config=config), project, tmp_path


def test_push_goes_to_the_remote_of_the_main_git_dir(setup):
    ctx, project, _ = setup
    done = host_push(ctx.host_tool, project, "-u", "origin", "b")
    assert done.returncode != 0
    assert "127.0.0.1" in done.stderr and "not allowed" not in done.stderr


def test_the_worktree_git_file_is_never_read(setup):
    ctx, project, tmp = setup
    evil = tmp / "evil-gitdir"
    subprocess.run(["git", "init", "-q", "--bare", str(evil)], check=True)
    git(evil, "config", "protocol.ext.allow", "always")
    git(evil, "config", "remote.origin.url", f"ext::sh -c touch% {tmp / 'ran'}")
    (project / ".worktrees" / "w" / ".git").write_text(f"gitdir: {evil}\n")
    host_push(ctx.host_tool, project, "origin", "b")
    assert not (tmp / "ran").exists()


def test_a_planted_commondir_is_refused_before_anything_runs(setup):
    ctx, project, tmp = setup
    (project / ".git" / "commondir").write_text(str(tmp / "elsewhere"))
    with pytest.raises(GitError, match="commondir"):
        host_push(ctx.host_tool, project, "origin", "b")


def test_a_project_whose_git_is_a_file_is_refused(setup):
    ctx, project, _ = setup
    with pytest.raises(GitError, match="not a folder"):
        host_push(ctx.host_tool, project / ".worktrees" / "w", "origin", "b")


def test_an_ext_remote_from_repo_config_does_not_run(setup):
    ctx, project, tmp = setup
    git(project, "config", "protocol.ext.allow", "always")
    git(project, "remote", "set-url", "origin", f"ext::sh -c touch% {tmp / 'ran'}")
    done = host_push(ctx.host_tool, project, "origin", "b")
    assert done.returncode != 0 and "not allowed" in done.stderr
    assert not (tmp / "ran").exists()


def test_a_file_remote_from_repo_config_is_refused(setup):
    ctx, project, tmp = setup
    subprocess.run(["git", "init", "-q", "--bare", str(tmp / "remote.git")], check=True)
    git(project, "config", "protocol.file.allow", "always")
    git(project, "remote", "set-url", "origin", f"file://{tmp / 'remote.git'}")
    done = host_push(ctx.host_tool, project, "origin", "b")
    assert done.returncode != 0 and "not allowed" in done.stderr


def test_an_ssh_command_from_repo_config_does_not_run(setup):
    ctx, project, tmp = setup
    git(project, "config", "core.sshCommand", f"touch {tmp / 'ran'}; false")
    git(project, "remote", "set-url", "origin", "ssh://git@127.0.0.1:1/x.git")
    done = host_push(ctx.host_tool, project, "origin", "b")
    assert done.returncode != 0
    assert not (tmp / "ran").exists()


def fill(project, flags, log):
    """Ask git for https://example.com credentials with `flags`; the helpers that ran."""
    log.write_text("")
    subprocess.run(
        ["git", f"--git-dir={project / '.git'}", *flags, "credential", "fill"],
        input="protocol=https\nhost=example.com\npath=org/x.git\n\n",
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return log.read_text().split()


def test_only_the_users_global_credential_helpers_run(setup):
    _, project, tmp = setup
    log = tmp / "log"
    (tmp / "global").write_text(
        '[credential "https://example.com"]\n'
        "\thelper =\n"
        f'\thelper = "!echo GLOBAL >> {log}; true"\n'
    )
    git(project, "config", "credential.helper", f"!echo REPO >> {log}; true")
    git(project, "config", "credential.https://example.com.helper", f"!echo URL >> {log}; true")
    git(
        project, "config", "credential.https://example.com/org.helper", f"!echo PATH >> {log}; true"
    )
    git(project, "config", "core.askPass", str(tmp / "askpass"))
    (tmp / "askpass").write_text(f"#!/bin/sh\necho ASKPASS >> {log}\n")
    (tmp / "askpass").chmod(0o755)
    assert "REPO" in fill(project, [], log)
    assert fill(project, push_config(project), log) == ["GLOBAL"]


def test_no_global_helper_means_no_helper(setup):
    _, project, tmp = setup
    log = tmp / "log"
    git(project, "config", "credential.helper", f"!echo REPO >> {log}; true")
    assert fill(project, push_config(project), log) == []


def test_a_push_over_https_reaches_the_remote(setup, monkeypatch):
    ctx, project, tmp = setup
    remotes = tmp / "remotes"
    subprocess.run(["git", "init", "-q", "--bare", str(remotes / "x.git")], check=True)
    with https_git_server(remotes, tmp) as (url, cert):
        monkeypatch.setenv("GIT_SSL_CAINFO", str(cert))
        git(project, "remote", "set-url", "origin", f"{url}/x.git")
        done = host_push(ctx.host_tool, project, "origin", "b")
    assert done.returncode == 0, done.stderr
    heads = subprocess.run(
        ["git", "-C", str(remotes / "x.git"), "branch", "--list"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "b" in heads.split()


def rev(repo, ref):
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", ref], check=True, capture_output=True, text=True
    ).stdout.strip()


REFSPEC = "+refs/heads/main:refs/remotes/origin/main"


def test_fetch_updates_origin_main_and_ignores_a_repo_helper(setup, monkeypatch):
    ctx, project, tmp = setup
    remotes = tmp / "remotes"
    subprocess.run(["git", "init", "-q", "--bare", str(remotes / "x.git")], check=True)
    git(project, "config", "credential.helper", f"!touch {tmp / 'ran'}; true")
    with https_git_server(remotes, tmp) as (url, cert):
        monkeypatch.setenv("GIT_SSL_CAINFO", str(cert))
        git(project, "remote", "set-url", "origin", f"{url}/x.git")
        git(project, "push", "-q", "origin", "main")
        git(project, *ID, "commit", "-q", "--allow-empty", "-m", "two")
        git(project, "push", "-q", "origin", "main")
        done = host_fetch(ctx.host_tool, project, "origin", REFSPEC)
    assert done.returncode == 0, done.stderr
    assert rev(project, "origin/main") == rev(project, "main")
    assert not (tmp / "ran").exists()


def test_fetch_with_a_plus_refspec_follows_a_force_pushed_main(setup, monkeypatch):
    ctx, project, tmp = setup
    remotes = tmp / "remotes"
    subprocess.run(["git", "init", "-q", "--bare", str(remotes / "x.git")], check=True)
    with https_git_server(remotes, tmp) as (url, cert):
        monkeypatch.setenv("GIT_SSL_CAINFO", str(cert))
        git(project, "remote", "set-url", "origin", f"{url}/x.git")
        git(project, *ID, "commit", "-q", "--allow-empty", "-m", "two")
        git(project, "push", "-q", "origin", "main")
        assert host_fetch(ctx.host_tool, project, "origin", REFSPEC).returncode == 0
        git(project, "checkout", "-q", "--detach", "HEAD~1")
        git(project, *ID, "commit", "-q", "--allow-empty", "-m", "other")
        git(project, "push", "-q", "-f", "origin", "HEAD:main")
        done = host_fetch(ctx.host_tool, project, "origin", REFSPEC)
    assert done.returncode == 0, done.stderr
    assert rev(project, "origin/main") == rev(project, "HEAD")
