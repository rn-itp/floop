# ABOUTME: Runs git through an Executor, and git push on the host from the main .git, always with
# ABOUTME: repo hooks and fsmonitor off: an agent can write those, and git would run its code.
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from floop.executor import Completed, Executor

# The one list of git settings every git floop starts gets: as `-c` flags (SAFE_GIT, run_git,
# host_git_config) and as GIT_CONFIG_COUNT variables (host tools). Hooks and fsmonitor are off
# because an agent can write them. Signing is off because stdin is closed: gpg cannot prompt.
GIT_SAFETY = (
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    ("commit.gpgsign", "false"),
    ("tag.gpgsign", "false"),
)
SAFE_GIT = ("git", *(arg for key, value in GIT_SAFETY for arg in ("-c", f"{key}={value}")))

# A host push talks to the network with the user's logins, so repo config must not choose the
# transport, the ssh program or a password prompt. A `protocol.<name>.allow` in a config file
# beats `-c protocol.allow=never`, so the transports that run local commands are named too.
PUSH_SAFETY = (
    ("protocol.allow", "never"),
    ("protocol.https.allow", "always"),
    ("protocol.ssh.allow", "always"),
    ("protocol.file.allow", "never"),
    ("protocol.ext.allow", "never"),
    ("protocol.fd.allow", "never"),
    ("core.sshCommand", "ssh"),
    ("core.askPass", ""),
)


class GitError(Exception):
    """A git command exited non-zero."""


def run_git(executor: Executor, cwd: Path, *args: str, check: bool = True) -> Completed:
    done = executor.run([*SAFE_GIT, *args], cwd=cwd)
    if check and done.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr.strip()}")
    return done


def main_git_dir(project: Path) -> Path:
    """`<project>/.git`, when it is a real folder that does not point git elsewhere."""
    git_dir = project / ".git"
    if git_dir.is_symlink() or not git_dir.is_dir():
        raise GitError(f"{git_dir} is not a folder: push from the main checkout of the project")
    if os.path.lexists(git_dir / "commondir"):
        raise GitError(f"{git_dir / 'commondir'} exists: git would read config from elsewhere")
    return git_dir


def global_credential_helpers(folder: Path) -> list[tuple[str, str]]:
    """The `credential.helper` and `credential.<url>.helper` entries of the user's own global
    config (includes resolved for `folder`), in order; empty values (resets) included."""
    done = subprocess.run(
        [*SAFE_GIT, "-C", str(folder), "config", "--global", "--includes", "-z"]
        + ["--get-regexp", r"^credential\..*helper$"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        return []
    helpers = []
    for entry in filter(None, done.stdout.split("\0")):
        key, _, value = entry.partition("\n")
        helpers.append((key, value))
    return helpers


def push_config(project: Path) -> list[str]:
    """`-c` flags for a host push: PUSH_SAFETY, and only the user's global credential helpers.
    `credential.helper=` empties the helper list of every scope (repo, global, system; also
    url-specific helpers), then the global ones are added back."""
    settings = [("credential.helper", ""), *global_credential_helpers(project), *PUSH_SAFETY]
    return [arg for key, value in settings for arg in ("-c", f"{key}={value}")]


def host_push(host_tool: Callable[..., Completed], project: Path, *args: str) -> Completed:
    """`git push <args>` on the host (pass `ctx.host_tool`), from `<project>/.git` with
    `--git-dir`, so a worktree's `.git` file and anything it points to are never read."""
    git_dir = main_git_dir(project)
    argv = [*SAFE_GIT, f"--git-dir={git_dir}", *push_config(project), "push", *args]
    return host_tool(argv, project)


def host_fetch(host_tool: Callable[..., Completed], project: Path, *args: str) -> Completed:
    """`git fetch <args>` on the host, with the same safety as `host_push`."""
    git_dir = main_git_dir(project)
    argv = [*SAFE_GIT, f"--git-dir={git_dir}", *push_config(project), "fetch", *args]
    return host_tool(argv, project)
