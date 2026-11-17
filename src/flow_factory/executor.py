# ABOUTME: The Executor protocol (everything that runs project code goes through one) and the
# ABOUTME: local executor, which runs plain subprocesses on the host with no isolation.
import os
import signal
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from flow_factory.config import (
    AVAILABLE_EXECUTORS,
    DEFAULT_COMMAND_TIMEOUT_MIN,
    Config,
    IsolationProfile,
)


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
    sandbox: str | None
    """The sbx sandbox name this executor runs in; None when it uses no sandbox."""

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
        stdin_path: Path | None = None,
    ) -> subprocess.Popen[str]:
        """Start a long-running command: stdin from `stdin_path` (empty when None), stdout a
        text pipe to read line by line, stderr written to `stderr_path`, in its own process
        group."""
        ...

    def kill(self, proc: subprocess.Popen[str]) -> None:
        """Kill a spawned command and everything it started."""
        ...

    def kill_ref(self, proc: subprocess.Popen[str]) -> dict[str, Any] | None:
        """What `kill_leftover` needs, besides the host pid, to kill this spawned command after
        the flow-factory process died. None when the host process group is enough."""
        ...

    def stage(self, folder: Path, name: str) -> Path:
        """Make a host folder of generated files available to commands, at a fresh place
        outside the workspace; returns its path as commands see it."""
        ...


class LocalExecutor:
    """Plain subprocesses on the host. No isolation; for debugging the factory."""

    sandbox = None

    def __init__(
        self,
        default_timeout_s: float = DEFAULT_COMMAND_TIMEOUT_MIN * 60,
        workspace: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.project_env = dict(env or {})
        self.agent_home = Path.home()
        self.default_timeout_s = default_timeout_s
        self.workspace = workspace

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
        check_cwd(self.workspace, cwd)
        limit = self.default_timeout_s if timeout is None else timeout
        return run_captured(list(argv), cwd, self._env(env), stdin, limit, argv[0])

    def spawn(
        self,
        argv: Sequence[str],
        cwd: Path,
        stderr_path: Path,
        env: Mapping[str, str] | None = None,
        stdin_path: Path | None = None,
    ) -> subprocess.Popen[str]:
        check_cwd(self.workspace, cwd)
        with stderr_path.open("w") as stderr, open_stdin(stdin_path) as stdin:
            return subprocess.Popen(
                list(argv),
                cwd=cwd,
                env=self._env(env),
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                start_new_session=True,
            )

    def kill(self, proc: subprocess.Popen[str]) -> None:
        kill_process_group(proc.pid)

    def kill_ref(self, proc: subprocess.Popen[str]) -> dict[str, Any] | None:
        return None

    def stage(self, folder: Path, name: str) -> Path:
        # The run folder is already outside the workspace and the agent runs as the host user.
        return folder

    def _env(self, extra: Mapping[str, str] | None) -> dict[str, str]:
        return {**os.environ, **self.project_env, **(extra or {})}


KILL_DRAIN_S = 5.0


def run_captured(
    argv: list[str],
    cwd: Path,
    env: Mapping[str, str] | None,
    stdin: str | None,
    limit: float,
    label: str,
    kill_more: Callable[[], None] | None = None,
) -> Completed:
    """Run a host command to completion with captured output. On timeout or any exception
    (Ctrl-C) its process group is killed, then `kill_more` (what the group cannot reach)."""
    # Own process group, so a timeout also kills what the command forked (Maven's JVM).
    with subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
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
            if kill_more is not None:
                kill_more()
            raise ExecutorTimeout(f"{label} timed out after {limit / 60:g} min") from exc
        except BaseException:
            # Ctrl-C: the group is not in the terminal's foreground group, so it never got
            # the SIGINT itself.
            _kill_group(proc)
            if kill_more is not None:
                kill_more()
            raise
    return Completed(proc.returncode, stdout, stderr)


def check_cwd(workspace: Path | None, cwd: Path) -> None:
    if workspace is not None and not cwd.resolve().is_relative_to(workspace.resolve()):
        raise ExecutorError(f"{cwd} is outside the workspace {workspace}")


def open_stdin(path: Path | None):
    return path.open("rb") if path is not None else open(os.devnull, "rb")


def kill_process_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # Gone already, or only the zombie leader is left (macOS refuses killpg then).
        pass


def _kill_group(proc: subprocess.Popen[str]) -> None:
    """Kill the command's process group and reap the leader. A process that left the group
    (setsid) may still hold the output pipes; those are closed instead of waited on."""
    kill_process_group(proc.pid)
    try:
        proc.communicate(timeout=KILL_DRAIN_S)
    except subprocess.TimeoutExpired:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()
        proc.wait()


def resolve_isolation(config: Config, isolation: str) -> IsolationProfile:
    """The isolation profile for a name, refused if config.toml does not define it or if it
    resolves to an executor weaker than min_executor."""
    profile = config.isolation.get(isolation)
    if profile is None:
        known = ", ".join(sorted(config.isolation)) or "none"
        raise ExecutorError(
            f"isolation profile {isolation!r} is not defined in config.toml (defined: {known})"
        )
    rank = AVAILABLE_EXECUTORS.index
    if rank(profile.executor) < rank(config.min_executor):
        raise ExecutorError(
            f"isolation profile {isolation!r} uses executor {profile.executor!r}, below "
            f'min_executor = "{config.min_executor}" in config.toml'
        )
    return profile


def check_workspace(config: Config, workspace: Path) -> None:
    """Refuse a workspace (the folder an executor mounts) that would expose far more than a
    project: the file system root, the home folder, or the factory home with its config."""
    if not workspace.is_absolute():
        raise ExecutorError(f"workspace {workspace} must be an absolute path")
    resolved = workspace.resolve()
    # The home folder or anything above it (/, /Users) would expose every file of the user.
    if Path.home().resolve().is_relative_to(resolved):
        raise ExecutorError(f"workspace {workspace} exposes too much; use a project folder")
    if config.home.resolve().is_relative_to(resolved):
        raise ExecutorError(f"workspace {workspace} contains the factory home {config.home}")


def executor_for(config: Config, isolation: str, workspace: Path) -> Executor:
    """The executor for an isolation profile name, bound to a workspace (the host folder it
    mounts; commands run in it or below). Only config.toml maps names to executors."""
    profile = resolve_isolation(config, isolation)
    check_workspace(config, workspace)
    if profile.executor == "local":
        return LocalExecutor(
            default_timeout_s=config.command_timeout_min * 60,
            workspace=workspace,
            env=config.env_for(workspace),
        )
    if profile.executor == "sbx":
        from flow_factory.sbx import SbxExecutor  # sbx builds on this module

        return SbxExecutor(config, isolation, profile, workspace)
    raise ExecutorError(f"executor {profile.executor!r} is not available")


def kill_leftover(kill_ref: dict[str, Any] | None) -> None:
    """Kill what a spawned command left running after the flow-factory process died, beyond
    its host process group (see Executor.kill_ref)."""
    if kill_ref is not None and kill_ref.get("executor") == "sbx":
        from flow_factory.sbx import kill_tagged

        kill_tagged(kill_ref["sandbox"], kill_ref["tag"])
