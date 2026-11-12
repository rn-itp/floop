# ABOUTME: The Executor protocol (everything that runs project code goes through one) and the
# ABOUTME: local executor, which runs plain subprocesses on the host with no isolation.
import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from flow_factory.config import Config


class ExecutorError(Exception):
    """The executor itself failed (not the command it ran)."""


class ExecutorTimeout(ExecutorError):
    """A command ran longer than its timeout and was killed."""


@dataclass(frozen=True)
class Completed:
    returncode: int
    stdout: str
    stderr: str


class Executor(Protocol):
    agent_home: Path
    """$HOME as a process started by this executor sees it."""

    def ensure_ready(self) -> None: ...

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
        timeout: float | None = None,
    ) -> Completed: ...

    def spawn(
        self,
        argv: Sequence[str],
        cwd: Path,
        stderr_path: Path,
        env: Mapping[str, str] | None = None,
    ) -> subprocess.Popen[str]:
        """Start a long-running command: stdin empty, stdout a text pipe to read line by line,
        stderr written to `stderr_path`, in its own process group."""
        ...


class LocalExecutor:
    """Plain subprocesses on the host. No isolation; for debugging the factory."""

    def __init__(self) -> None:
        self.agent_home = Path.home()

    def ensure_ready(self) -> None:
        return None

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
        timeout: float | None = None,
    ) -> Completed:
        try:
            done = subprocess.run(
                list(argv),
                cwd=cwd,
                env=self._env(env),
                input=stdin,
                stdin=None if stdin is not None else subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise ExecutorTimeout(f"{argv[0]} timed out after {timeout}s") from exc
        return Completed(done.returncode, done.stdout, done.stderr)

    def spawn(
        self,
        argv: Sequence[str],
        cwd: Path,
        stderr_path: Path,
        env: Mapping[str, str] | None = None,
    ) -> subprocess.Popen[str]:
        with stderr_path.open("w") as stderr:
            return subprocess.Popen(
                list(argv),
                cwd=cwd,
                env=self._env(env),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                start_new_session=True,
            )

    @staticmethod
    def _env(extra: Mapping[str, str] | None) -> dict[str, str]:
        return {**os.environ, **(extra or {})}


def executor_for(config: Config, isolation: str) -> Executor:
    """The executor for an isolation profile name. Only config.toml maps names to executors."""
    profile = config.isolation.get(isolation)
    if profile is None:
        known = ", ".join(sorted(config.isolation)) or "none"
        raise ExecutorError(
            f"isolation profile {isolation!r} is not defined in config.toml (defined: {known})"
        )
    if profile.executor == "local":
        return LocalExecutor()
    raise ExecutorError(f"executor {profile.executor!r} is not available")
