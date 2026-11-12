# ABOUTME: The Executor protocol (everything that runs project code goes through one) and the
# ABOUTME: local executor, which runs plain subprocesses on the host with no isolation.
import os
import signal
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from flow_factory.config import DEFAULT_COMMAND_TIMEOUT_MIN, Config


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
    ) -> Completed:
        """Run a command to completion. `timeout` is in seconds; None means the executor's
        default. On timeout the whole process group is killed and ExecutorTimeout raised."""
        ...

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

    def __init__(self, default_timeout_s: float = DEFAULT_COMMAND_TIMEOUT_MIN * 60) -> None:
        self.agent_home = Path.home()
        self.default_timeout_s = default_timeout_s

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
        limit = self.default_timeout_s if timeout is None else timeout
        # Own process group, so a timeout also kills what the command forked (Maven's JVM).
        with subprocess.Popen(
            list(argv),
            cwd=cwd,
            env=self._env(env),
            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        ) as proc:
            try:
                stdout, stderr = proc.communicate(stdin, timeout=limit)
            except subprocess.TimeoutExpired as exc:
                _kill_group(proc)
                raise ExecutorTimeout(f"{argv[0]} timed out after {limit / 60:g} min") from exc
            except BaseException:
                # Ctrl-C: the group is not in the terminal's foreground group, so it never got
                # the SIGINT itself.
                _kill_group(proc)
                raise
        return Completed(proc.returncode, stdout, stderr)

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


KILL_DRAIN_S = 5.0


def _kill_group(proc: subprocess.Popen[str]) -> None:
    """Kill the command's process group and reap the leader. A process that left the group
    (setsid) may still hold the output pipes; those are closed instead of waited on."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # Gone already, or only the zombie leader is left (macOS refuses killpg then).
        pass
    try:
        proc.communicate(timeout=KILL_DRAIN_S)
    except subprocess.TimeoutExpired:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()
        proc.wait()


def executor_for(config: Config, isolation: str) -> Executor:
    """The executor for an isolation profile name. Only config.toml maps names to executors."""
    profile = config.isolation.get(isolation)
    if profile is None:
        known = ", ".join(sorted(config.isolation)) or "none"
        raise ExecutorError(
            f"isolation profile {isolation!r} is not defined in config.toml (defined: {known})"
        )
    if profile.executor == "local":
        return LocalExecutor(default_timeout_s=config.command_timeout_min * 60)
    raise ExecutorError(f"executor {profile.executor!r} is not available")
