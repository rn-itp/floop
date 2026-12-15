# ABOUTME: The Executor protocol (everything that runs project code goes through one) and the
# ABOUTME: local executor, which runs plain subprocesses on the host with no isolation.
import codecs
import io
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import floop
from floop import stopping
from floop.command_log import CommandLog, CommandRecord, command_status
from floop.config import (
    AVAILABLE_EXECUTORS,
    DEFAULT_COMMAND_TIMEOUT_MIN,
    Config,
    IsolationProfile,
)
from floop.discovery import floop_folders, general_flow_dirs
from floop.trust import trusted_projects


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
    workspace: Path | None
    """The host folder commands may run in (mounted in a sandbox); None: anywhere (local)."""
    add_dirs: Sequence[Path]
    """Extra folders every agent call gets as `--add-dir` (from the project's config)."""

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
        the floop process died. None when the host process group is enough."""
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
        commands: CommandLog | None = None,
        add_dirs: Sequence[Path] = (),
    ) -> None:
        self.commands = commands
        self.add_dirs = tuple(add_dirs)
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
        record = self.commands.start(argv, cwd, "local") if self.commands is not None else None
        return run_captured(list(argv), cwd, self._env(env), stdin, limit, argv[0], record=record)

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
    record: CommandRecord | None = None,
) -> Completed:
    """Run a host command to completion with captured output, streamed line by line into
    `record`'s log when given. On timeout or any exception (Ctrl-C) its process group is
    killed, then `kill_more` (what the group cannot reach); the record is closed either way."""
    proc: subprocess.Popen[bytes] | None = None
    readers: list[_Reader] = []
    timed_out = False

    def stop() -> None:
        # Called from another thread when the run goes to sleep; this thread then raises.
        if proc is not None:
            kill_process_group(proc.pid)
            if kill_more is not None:
                kill_more()

    try:
        with stopping.tracked(stop):
            # Own process group, so a timeout also kills what the command forked (Maven's JVM).
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                start_new_session=True,
            )
            assert proc.stdout is not None and proc.stderr is not None
            deadline = time.monotonic() + limit
            readers = [_Reader(proc.stdout, record), _Reader(proc.stderr, record)]
            if stdin is not None:
                assert proc.stdin is not None
                threading.Thread(
                    target=_write_stdin, args=(proc.stdin, stdin.encode()), daemon=True
                ).start()
            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
            for reader in readers:
                reader.thread.join(max(0.0, deadline - time.monotonic()))
                if reader.thread.is_alive():
                    raise subprocess.TimeoutExpired(argv, limit)
            # Killed for a sleep: not an exit code the flow should see as the command's own.
            stopping.check()
    except BaseException as exc:
        timed_out = isinstance(exc, subprocess.TimeoutExpired)
        if proc is not None:
            _kill_group(proc, readers)
            if kill_more is not None:
                kill_more()
        if record is not None:
            record.finish(command_status(None, timed_out=timed_out, raised=True), None)
        if timed_out:
            raise ExecutorTimeout(f"{label} timed out after {limit / 60:g} min") from exc
        # Ctrl-C: the group is not in the terminal's foreground group, so it never got the
        # SIGINT itself (hence the kill above). A sleep (RunStopping) killed it already.
        raise
    _close_pipes(proc)
    if record is not None:
        record.finish(command_status(proc.returncode), proc.returncode)
    return Completed(proc.returncode, readers[0].text(), readers[1].text())


class _Reader:
    """Reads one pipe in a thread: each line goes to the record's log as it arrives and into a
    buffer for the caller."""

    def __init__(self, pipe, record: CommandRecord | None) -> None:
        self._pipe = pipe
        self._record = record
        self._lines: list[str] = []
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def text(self) -> str:
        return "".join(self._lines)

    def _read(self) -> None:
        decoder = io.IncrementalNewlineDecoder(
            codecs.getincrementaldecoder("utf-8")(errors="replace"), translate=True
        )
        pending = ""
        try:
            while chunk := self._pipe.read(65536):
                pending += decoder.decode(chunk)
                *lines, pending = pending.split("\n")
                for line in lines:
                    self._emit(line + "\n")
            pending += decoder.decode(b"", final=True)
        except (OSError, ValueError):
            # The pipe was closed under us: a process that left the group still held it.
            pass
        if pending:
            self._emit(pending)

    def _emit(self, text: str) -> None:
        self._lines.append(text)
        if self._record is not None:
            self._record.write(text)


def _write_stdin(pipe, data: bytes) -> None:
    try:
        pipe.write(data)
    except OSError:
        pass  # The command exited without reading it all.
    finally:
        try:
            pipe.close()
        except OSError:
            pass


def _close_pipes(proc: subprocess.Popen[bytes]) -> None:
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass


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


def _kill_group(proc: subprocess.Popen[bytes], readers: Sequence[_Reader]) -> None:
    """Kill the command's process group and reap the leader. A process that left the group
    (setsid) may still hold the output pipes; those are closed instead of waited on."""
    kill_process_group(proc.pid)
    proc.wait()
    drain_by = time.monotonic() + KILL_DRAIN_S
    for reader in readers:
        reader.thread.join(max(0.0, drain_by - time.monotonic()))
    _close_pipes(proc)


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
    project: the file system root, the home folder, or the factory home with its config; or
    that is inside the factory home (other runs' artifacts and call configs)."""
    if not workspace.is_absolute():
        raise ExecutorError(f"workspace {workspace} must be an absolute path")
    resolved = workspace.resolve()
    # The home folder or anything above it (/, /Users) would expose every file of the user.
    if Path.home().resolve().is_relative_to(resolved):
        raise ExecutorError(f"workspace {workspace} exposes too much; use a project folder")
    if config.home.resolve().is_relative_to(resolved):
        raise ExecutorError(f"workspace {workspace} contains the factory home {config.home}")
    if resolved.is_relative_to(config.home.resolve()):
        raise ExecutorError(f"workspace {workspace} is inside the factory home {config.home}")


def floop_code(config: Config, workspace: Path) -> list[Path]:
    """What the host runs as floop itself: every `.floop` folder the walk from the workspace
    finds (flows, personal choices), the `.floop` of each trusted project (for a workspace above
    a project), the general flow folders, the floop package and the Python environment floop
    runs in. An agent must never be able to change them. It does not depend on the cwd."""
    return [
        *floop_folders(config, workspace),
        *(p / ".floop" for p in trusted_projects(config)),
        *general_flow_dirs(config),
        Path(floop.__file__).parent,
        Path(sys.prefix),
    ]


def code_in_workspace(workspace: Path, code: Sequence[Path]) -> list[Path]:
    """The real paths of `code` inside the workspace, outermost only, sorted: what a writable
    workspace must not expose for writing. ExecutorError when the workspace is code itself."""
    root = workspace.resolve()
    real = [path.resolve() for path in code]
    for path in real:
        if root.is_relative_to(path):
            raise ExecutorError(
                f"workspace {workspace} is inside floop's own code ({path}), which an agent "
                "must not be able to change"
            )
    inside = {path for path in real if path.is_relative_to(root)}
    return sorted(p for p in inside if not any(p != q and p.is_relative_to(q) for q in inside))


def check_no_commondir(repo: Path) -> None:
    """Refuse a main repository whose `.git` holds a `commondir` file. Only a linked
    worktree's git folder has one; in a main repository it points the host's git at another
    config and hooks folder (any git command, also with core.hooksPath set on the command line:
    aliases, pager, fsmonitor), which an agent can write. Call it before host git use too."""
    commondir = repo / ".git" / "commondir"
    if commondir.exists() or commondir.is_symlink():
        raise ExecutorError(
            f"{commondir} exists: it would make git read another config and hooks; check where "
            "it points, then delete it"
        )


def executor_for(
    config: Config, isolation: str, workspace: Path, commands: CommandLog | None = None
) -> Executor:
    """The executor for an isolation profile name, bound to a workspace (the host folder it
    mounts; commands run in it or below). Only config.toml maps names to executors. Given a
    `commands` log, the executor records every command it runs."""
    profile = resolve_isolation(config, isolation)
    check_workspace(config, workspace)
    if profile.executor == "local":
        settings = config.settings_for(workspace)
        if settings.hidden:
            # local cannot hide anything; running with the secret visible breaks the promise.
            raise ExecutorError(
                f"project {workspace} has hidden paths, which the local executor cannot hide; "
                "use an sbx isolation profile"
            )
        code = code_in_workspace(workspace, floop_code(config, workspace))
        if code:
            # local cannot make them read-only; sbx mounts them read-only (SbxExecutor).
            raise ExecutorError(
                f"workspace {workspace} holds floop's own code ({', '.join(map(str, code))}), "
                "which the local executor cannot protect from agents; use an sbx isolation "
                "profile"
            )
        return LocalExecutor(
            default_timeout_s=config.command_timeout_min * 60,
            workspace=workspace,
            env=config.env_for(workspace),
            commands=commands,
            add_dirs=settings.add_dirs,
        )
    if profile.executor == "sbx":
        from floop.sbx import SbxExecutor  # sbx builds on this module

        return SbxExecutor(config, isolation, profile, workspace, commands)
    raise ExecutorError(f"executor {profile.executor!r} is not available")


def kill_leftover(kill_ref: dict[str, Any] | None) -> None:
    """Kill what a spawned command left running after the floop process died, beyond
    its host process group (see Executor.kill_ref)."""
    if kill_ref is not None and kill_ref.get("executor") == "sbx":
        from floop.sbx import kill_tagged_or_warn

        kill_tagged_or_warn(kill_ref["sandbox"], kill_ref["tag"])
