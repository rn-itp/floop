# ABOUTME: The sbx executor: commands run in a Docker Sandboxes microVM, one sandbox per (workspace,
# ABOUTME: isolation profile), the workspace mounted at the same path. Kills reach inside it.
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from floop.command_log import CommandLog
from floop.config import Config, IsolationProfile
from floop.executor import (
    Completed,
    ExecutorError,
    check_cwd,
    check_no_commondir,
    code_in_workspace,
    floop_code,
    kill_process_group,
    open_stdin,
    run_captured,
)

AGENT_HOME = Path("/home/agent")
STAGE_ROOT = AGENT_HOME / "floop-call"
TAG_VAR = "FLOOP_TAG"
# `sbx exec` exits 125 when it could not run the command (no such sandbox, sbx failure).
SBX_FAILED = 125
SBX_TIMEOUT_S = 300
# A kill must never hang a Ctrl-C or a claim for long.
KILL_TIMEOUT_S = 30
# Sandboxes (name, mounts) known to be ready in this process; otherwise an `sbx ls` per call.
_READY: set[tuple[str, tuple[str, ...]]] = set()

# Kills every process whose environment carries the tag (children inherit it). Killing the host
# `sbx exec` does not stop the command inside the sandbox. Two passes catch a fork mid-loop.
_KILL_TAGGED = (
    'for pass in 1 2; do for d in /proc/[0-9]*; do if tr "\\0" "\\n" < "$d/environ" 2>/dev/null'
    ' | grep -qx "$1"; then kill -9 "${d#/proc/}" 2>/dev/null; fi; done; done; true'
)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:24].strip("-")


def sandbox_name(
    workspace: Path,
    isolation: str,
    profile: IsolationProfile,
    template: str | None,
    mounts_readonly: Sequence[Path] = (),
    hidden: Sequence[Path] = (),
    floop_code: Sequence[Path] = (),
) -> str:
    """One sandbox per (workspace, isolation profile): readable, and stable for a path. The
    hash covers everything the sandbox is made from, so two profiles whose readable parts
    collide never share one, and a changed template or mount gets a fresh sandbox."""
    parts = [str(workspace), isolation, profile.mount, template or ""]
    # Only when set, so a sandbox made without them keeps its name.
    if mounts_readonly:
        parts += ["readonly-mounts", *map(str, mounts_readonly)]
    if hidden:
        parts += ["hidden", *map(str, hidden)]
    if floop_code:
        parts += ["floop-code", *map(str, floop_code)]
    made_from = "\0".join(parts)
    digest = hashlib.sha256(made_from.encode()).hexdigest()[:8]
    return f"floop-{_slug(workspace.name) or 'ws'}-{digest}-{_slug(isolation) or 'profile'}"


def protected_git_paths(workspace: Path) -> list[Path]:
    """What a read-write sandbox mounts read-only so an agent cannot plant code that the host
    user's own git would run: `.git/hooks` and `.git/config`, when `.git` is a folder. A `.git`
    file (linked worktree, submodule) points outside the workspace, which is not mounted at all.
    A missing `hooks` folder is created: a mount source must exist."""
    git_dir = workspace / ".git"
    if git_dir.is_symlink() or not git_dir.is_dir():
        return []
    hooks = git_dir / "hooks"
    hooks.mkdir(exist_ok=True)
    return [hooks, git_dir / "config"]


def pinned_git_dir(workspace: Path) -> list[Path]:
    """`.git`, when it is a folder, mounted again (read-write) at its own path in a read-write
    sandbox: a mount point cannot be renamed or replaced, also not by root (spike 27).
    Otherwise an agent could move `.git` away, protected mounts and all, and put one with its
    own hooks and config in its place."""
    git_dir = workspace / ".git"
    return [git_dir] if git_dir.is_dir() and not git_dir.is_symlink() else []


def create_argv(
    name: str,
    workspace: Path,
    profile: IsolationProfile,
    scratch: Path,
    template: str | None,
    protected: Sequence[Path] = (),
    extra: Sequence[Path] = (),
    masks: Sequence[tuple[Path, Path]] = (),
    pinned: Sequence[Path] = (),
) -> list[str]:
    """`masks` are (mask, hidden path) pairs: the mask is mounted read-only over the path.
    `pinned` folders inside the workspace are mounted again, read-write, before `protected`."""
    # --skills off: otherwise sbx mounts its shared skills store into the agent's ~/.claude.
    argv = ["sbx", "create", "--no-input", "--no-progress", "--skills", "off", "--name", name]
    if template is not None:
        argv += ["-t", template]
    argv.append("claude")
    # After the workspace (and its protected paths); the masks last, so they cover everything.
    tail = [*(f"{path}:ro" for path in extra), *(f"{mask}:{path}:ro" for mask, path in masks)]
    if profile.mount == "readonly":
        # The primary workspace cannot be read-only: an empty scratch folder takes its place.
        return [*argv, str(scratch), f"{workspace}:ro", *tail]
    return [
        *argv,
        str(workspace),
        *map(str, pinned),
        *(f"{path}:ro" for path in protected),
        *tail,
    ]


def expected_mounts(
    workspace: Path,
    profile: IsolationProfile,
    scratch: Path,
    protected: Sequence[Path] = (),
    extra: Sequence[Path] = (),
    masks: Sequence[tuple[Path, Path]] = (),
    pinned: Sequence[Path] = (),
) -> list[str]:
    """The `mounts` that `sbx ls --json` reports for a sandbox made by create_argv."""
    tail = [*(f"{p}:{p}:ro" for p in extra), *(f"{mask}:{path}:ro" for mask, path in masks)]
    if profile.mount == "readonly":
        return [f"{scratch}:{scratch}", f"{workspace}:{workspace}:ro", *tail]
    return [
        f"{workspace}:{workspace}",
        *(f"{path}:{path}" for path in pinned),
        *(f"{path}:{path}:ro" for path in protected),
        *tail,
    ]


NESTED_GIT_DEPTH = 3
# Not searched for nested repos: big, generated, or (.worktrees) linked worktrees, whose `.git`
# is a file.
NESTED_GIT_SKIP = frozenset({".git", ".worktrees", "node_modules", ".venv", "target"})


def nested_git_dirs(workspace: Path, depth: int = NESTED_GIT_DEPTH) -> list[Path]:
    """`.git` folders of other repos in the workspace, at most `depth` folders down (a folder
    of repos, a vendored repo). Writable, their hooks and config would be unprotected.
    Symlinks are not followed: what they point to is not mounted."""
    found = []
    for entry in _sorted_entries(workspace):
        if entry.name in NESTED_GIT_SKIP or not entry.is_dir(follow_symlinks=False):
            continue
        child = Path(entry.path)
        git_dir = child / ".git"
        if git_dir.is_dir() and not git_dir.is_symlink():
            found.append(git_dir)
        if depth > 1:
            found += nested_git_dirs(child, depth - 1)
    return found


def _sorted_entries(folder: Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(folder) as entries:
            return sorted(entries, key=lambda e: e.name)
    except OSError:
        return []


def mask_for(home: Path, path: Path) -> Path:
    """The empty file or folder (never written to) that hides `path`; created when missing."""
    root = home / "masks"
    root.mkdir(parents=True, exist_ok=True)
    if path.is_dir():
        mask = root / "empty-dir"
        mask.mkdir(exist_ok=True)
    else:
        mask = root / "empty-file"
        mask.touch(exist_ok=True)
    return mask


def merged_env(
    project_env: Mapping[str, str] | None, env: Mapping[str, str] | None, tag: str
) -> dict[str, str]:
    """What a command sees, lowest precedence first: the project's env, the caller's, and the
    factory's own tag, which nothing overrides."""
    return {**(project_env or {}), **(env or {}), TAG_VAR: tag}


def exec_argv(
    name: str,
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str] | None,
    tag: str,
    interactive: bool,
    project_env: Mapping[str, str] | None = None,
) -> list[str]:
    out = ["sbx", "exec", "-w", str(cwd)]
    for key, value in merged_env(project_env, env, tag).items():
        out += ["-e", f"{key}={value}"]
    if interactive:
        out.append("-i")
    # `--`: nothing in argv is read as an sbx flag.
    return [*out, name, "--", *argv]


def kill_tagged(sandbox: str, tag: str) -> bool:
    """Kill, inside the sandbox, every process started by the `sbx exec` with this tag. Never
    raises: it runs while another error (or Ctrl-C) is on its way up. False if it failed."""
    try:
        done = subprocess.run(
            [
                "sbx",
                "exec",
                "-u",
                "root",
                sandbox,
                "--",
                "sh",
                "-c",
                _KILL_TAGGED,
                "sh",
                f"{TAG_VAR}={tag}",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=KILL_TIMEOUT_S,
            # Not in the terminal's foreground group: a second Ctrl-C must not stop the kill.
            start_new_session=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def kill_tagged_or_warn(sandbox: str, tag: str) -> None:
    """kill_tagged, saying on stderr when it failed: what the command started may then run on
    in the sandbox until the sandbox stops. Never raises."""
    if not kill_tagged(sandbox, tag):
        print(
            f"floop: could not kill what a command started in sandbox {sandbox} (tag {tag}); "
            "it may run until the sandbox stops",
            file=sys.stderr,
        )


def _sbx(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sbx", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=SBX_TIMEOUT_S,
    )


class SbxExecutor:
    """Commands run in the sandbox for (workspace, isolation profile), as user `agent`."""

    agent_home = AGENT_HOME

    def __init__(
        self,
        config: Config,
        isolation: str,
        profile: IsolationProfile,
        workspace: Path,
        commands: CommandLog | None = None,
    ) -> None:
        self.commands = commands
        # sbx mounts real paths: /var/folders/… on macOS is really /private/var/folders/….
        self.workspace = workspace.resolve()
        self.profile = profile
        settings = config.settings_for(self.workspace)
        self.template = settings.template
        self.project_env = dict(settings.env)
        # sbx mounts real paths, so these are resolved like the workspace.
        self.mounts_readonly = [_real(p) for p in settings.mounts_readonly]
        self.add_dirs = tuple(p.resolve() for p in settings.add_dirs)
        self.hidden = [_real(p if p.is_absolute() else self.workspace / p) for p in settings.hidden]
        self.home = config.home.resolve()
        # Mounted read-only like mounts_readonly, so agents cannot change what the host runs.
        self.floop_code = (
            code_in_workspace(self.workspace, floop_code(config))
            if profile.mount == "readwrite"
            else []
        )
        self.name = sandbox_name(
            self.workspace,
            isolation,
            profile,
            self.template,
            self.mounts_readonly,
            self.hidden,
            self.floop_code,
        )
        self.sandbox = self.name
        self.scratch = config.home.resolve() / "sandboxes" / self.name
        self.default_timeout_s = config.command_timeout_min * 60
        self._tags: dict[int, str] = {}

    def ensure_ready(self) -> None:
        # Every call, also for a ready sandbox: the previous call's agent could have written it.
        check_no_commondir(self.workspace)
        writable = self.profile.mount == "readwrite"
        protected = protected_git_paths(self.workspace) if writable else []
        pinned = pinned_git_dir(self.workspace) if writable else []
        for path in [*self.mounts_readonly, *self.hidden]:
            if not path.exists():
                raise ExecutorError(
                    f"{path} does not exist (mounts_readonly / hidden of {self.workspace})"
                )
        masks = [(mask_for(self.home, path), path) for path in self.hidden]
        expected = expected_mounts(
            self.workspace,
            self.profile,
            self.scratch,
            protected,
            [*self.floop_code, *self.mounts_readonly],
            masks,
            pinned,
        )
        if (self.name, tuple(expected)) in _READY:
            return
        nested = nested_git_dirs(self.workspace) if writable else []
        if nested:
            raise ExecutorError(
                f"{self.workspace} holds other git repos ({', '.join(map(str, nested))}), whose "
                "hooks and config a read-write sandbox cannot protect: give each repo its own "
                "project (a folder of repos gets a read-only sandbox)"
            )
        _check_login()
        found = _find(self.name)
        if found is None:
            self.scratch.mkdir(parents=True, exist_ok=True)
            done = self._sbx_recorded(
                create_argv(
                    self.name,
                    self.workspace,
                    self.profile,
                    self.scratch,
                    self.template,
                    protected,
                    [*self.floop_code, *self.mounts_readonly],
                    masks,
                    pinned,
                )
            )
            # Another run may have created it in the meantime.
            found = _find(self.name)
            if found is None:
                raise ExecutorError(
                    f"sbx create {self.name} failed ({done.returncode}): {done.stderr.strip()}"
                )

        if found.get("mounts") != expected:
            raise ExecutorError(
                f"sandbox {self.name} exists with other mounts ({found.get('mounts')}, expected "
                f"{expected}); remove it with: sbx rm {self.name}"
            )
        # Every first use per process, not just at creation: a failed or interrupted attempt,
        # a lost creation race, or an identity changed on the host all heal on the next run.
        self._sync_git_identity()
        _READY.add((self.name, tuple(expected)))

    def _sbx_recorded(self, argv: list[str]) -> Completed:
        """One of the executor's own `sbx` commands (not a query), with its output streamed to
        the command log when there is one."""
        record = self.commands.start(argv, self.workspace, self.name) if self.commands else None
        return run_captured(
            argv, self.workspace, None, None, SBX_TIMEOUT_S, f"sbx {argv[1]}", record=record
        )

    def _sync_git_identity(self) -> None:
        """Commits happen in the sandbox, so it needs the identity the host uses for this
        project. Templates carry toolchains only. A value the host lacks is left unset (a
        commit then fails with git's own message)."""
        for key in ("user.name", "user.email"):
            value = host_git_config(self.workspace, key)
            if value:
                done = self._sbx_recorded(
                    ["sbx", "exec", self.name, "git", "config", "--global", key, value]
                )
                if done.returncode != 0:
                    raise ExecutorError(f"cannot set {key} in {self.name}: {done.stderr.strip()}")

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
        tag = str(uuid.uuid4())
        record = self.commands.start(argv, cwd, self.name) if self.commands is not None else None
        done = run_captured(
            exec_argv(
                self.name,
                argv,
                cwd.resolve(),
                env,
                tag,
                interactive=stdin is not None,
                project_env=self.project_env,
            ),
            self.workspace,
            None,
            stdin,
            limit,
            argv[0],
            kill_more=lambda: kill_tagged_or_warn(self.name, tag),
            record=record,
        )
        if done.returncode == SBX_FAILED:
            raise ExecutorError(
                f"sbx could not run {argv[0]} in {self.name}: {done.stderr.strip()}"
            )
        return done

    def spawn(
        self,
        argv: Sequence[str],
        cwd: Path,
        stderr_path: Path,
        env: Mapping[str, str] | None = None,
        stdin_path: Path | None = None,
    ) -> subprocess.Popen[str]:
        check_cwd(self.workspace, cwd)
        tag = str(uuid.uuid4())
        command = exec_argv(
            self.name,
            argv,
            cwd.resolve(),
            env,
            tag,
            interactive=stdin_path is not None,
            project_env=self.project_env,
        )
        with stderr_path.open("w") as stderr, open_stdin(stdin_path) as stdin:
            proc = subprocess.Popen(
                command,
                cwd=self.workspace,
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                start_new_session=True,
            )
        self._tags[proc.pid] = tag
        return proc

    def kill(self, proc: subprocess.Popen[str]) -> None:
        kill_process_group(proc.pid)
        kill_tagged_or_warn(self.name, self._tags[proc.pid])

    def kill_ref(self, proc: subprocess.Popen[str]) -> dict[str, Any] | None:
        return {"executor": "sbx", "sandbox": self.name, "tag": self._tags[proc.pid]}

    def stage(self, folder: Path, name: str) -> Path:
        # Unguessable: an agent (root in its sandbox) could otherwise create the folder ahead of
        # time, and `sbx cp` would then copy into it, next to a planted settings.json.
        dest = STAGE_ROOT / f"{name}-{uuid.uuid4().hex[:12]}"
        made = self._sbx_recorded(["sbx", "exec", self.name, "mkdir", "-p", str(STAGE_ROOT)])
        if made.returncode != 0:
            raise ExecutorError(f"cannot prepare {STAGE_ROOT} in {self.name}: {made.stderr}")
        # dest does not exist yet, so the folder is copied to it (not into it).
        copied = self._sbx_recorded(["sbx", "cp", str(folder), f"{self.name}:{dest}"])
        if copied.returncode != 0:
            raise ExecutorError(f"sbx cp to {self.name} failed: {copied.stderr.strip()}")
        return dest


def _real(path: Path) -> Path:
    """The real path of a mount source, keeping a final symlink name (sbx mounts real parents)."""
    return path.parent.resolve() / path.name


def host_git_config(folder: Path, key: str) -> str | None:
    """A value from the user's own git config (not the repo's, which an agent can write),
    with includes resolved for `folder`, so `includeIf "gitdir:…"` identities apply."""
    done = subprocess.run(
        [
            "git",
            "-C",
            str(folder),
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "config",
            "--global",
            "--includes",
            key,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip() or None if done.returncode == 0 else None


def _find(name: str) -> dict[str, Any] | None:
    listed = _sbx("ls", "--json")
    if listed.returncode != 0:
        raise ExecutorError(f"sbx ls failed ({listed.returncode}): {listed.stderr.strip()}")
    return next((s for s in json.loads(listed.stdout) if s.get("name") == name), None)


def owned_sandboxes(home: Path) -> list[str]:
    """Sandboxes of this factory home: listed by `sbx ls`, named `floop-…`, with a scratch folder
    in `<home>/sandboxes`. Empty when sbx is not installed."""
    if shutil.which("sbx") is None:
        return []
    listed = _sbx("ls", "--json")
    if listed.returncode != 0:
        raise ExecutorError(f"sbx ls failed ({listed.returncode}): {listed.stderr.strip()}")
    root = home.resolve() / "sandboxes"
    names = (s.get("name") for s in json.loads(listed.stdout))
    return [
        n for n in names if isinstance(n, str) and n.startswith("floop-") and (root / n).is_dir()
    ]


def remove_sandbox(home: Path, name: str) -> None:
    """`sbx rm --force` the sandbox, then delete its scratch folder."""
    removed = _sbx("rm", "--force", name)
    if removed.returncode != 0:
        raise ExecutorError(f"sbx rm {name} failed: {removed.stderr.strip()}")
    for key in [k for k in _READY if k[0] == name]:
        _READY.discard(key)
    shutil.rmtree(home.resolve() / "sandboxes" / name, ignore_errors=True)


def _check_login() -> None:
    """Agents use the subscription login through sbx's global `anthropic` secret: the proxy
    swaps it in, so no sandbox ever holds the real token."""
    listed = _sbx("secret", "ls")
    if listed.returncode != 0:
        raise ExecutorError(f"sbx secret ls failed: {listed.stderr.strip()}")
    for line in listed.stdout.splitlines():
        if line.split()[:3] == ["(global)", "service", "anthropic"]:
            return
    raise ExecutorError(
        'sbx has no global "anthropic" secret, which agents in sandboxes log in with: '
        "sbx secret set anthropic"
    )
