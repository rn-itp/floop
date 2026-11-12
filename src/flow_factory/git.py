# ABOUTME: Runs git through an Executor. Repo hooks and fsmonitor are always switched off, because
# ABOUTME: an agent can write .git/hooks or core.fsmonitor and git would then run its code.
from pathlib import Path

from flow_factory.executor import Completed, Executor

SAFE_GIT = ("git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")


class GitError(Exception):
    """A git command exited non-zero."""


def run_git(executor: Executor, cwd: Path, *args: str, check: bool = True) -> Completed:
    done = executor.run([*SAFE_GIT, *args], cwd=cwd)
    if check and done.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr.strip()}")
    return done
