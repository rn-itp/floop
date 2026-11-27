# ABOUTME: FlowContext is what a flow's build(ctx) receives: the run id, run folder, parsed args,
# ABOUTME: the agent runner (ctx.agent) and write-once artifacts stored relative to the run folder.
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from langgraph.config import get_config
from pydantic import BaseModel

from floop import db
from floop.agents.runner import AgentRunner
from floop.command_log import CommandLog
from floop.config import Config
from floop.executor import Completed, Executor, executor_for
from floop.host_tool import run_host_tool

ARTIFACTS_DIR = "artifacts"


class ArtifactExistsError(Exception):
    """An artifact with this name was already written; artifacts are write-once."""


@dataclass(frozen=True)
class FlowContext:
    run_id: str | None
    run_dir: Path | None
    args: BaseModel | None
    agent: AgentRunner | None = None
    """Runs agent calls from inside a node; None when the graph is only drawn."""
    config: Config | None = None

    def executor(self, isolation: str, workspace: Path) -> Executor:
        """The executor for deterministic steps (tests, git), from an isolation profile name,
        bound to `workspace`: the host folder it mounts (commands run in it or below)."""
        if self.config is None:
            raise ValueError("executors are only available during a run")
        commands = None
        if self.run_id is not None and self.run_dir is not None:
            commands = CommandLog(self.config, self.run_id, self.run_dir)
        executor = executor_for(self.config, isolation, workspace, commands)
        executor.ensure_ready()
        if executor.sandbox is not None and self.run_id is not None:
            conn = db.open_db(self.config.home / "factory.db")
            try:
                db.record_sandbox(conn, self.run_id, executor.sandbox)
            finally:
                conn.close()
        return executor

    def host_tool(
        self,
        argv: Sequence[str],
        cwd: Path,
        stdin: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> Completed:
        """Run a trusted tool on the host (argv[0] must be in config.toml's host_tools), with
        the user's own logins. Never for project code. Recorded like executor commands."""
        if self.config is None:
            raise ValueError("host tools are only available during a run")
        commands = None
        if self.run_id is not None and self.run_dir is not None:
            commands = CommandLog(self.config, self.run_id, self.run_dir)
        return run_host_tool(self.config, commands, argv, cwd, stdin, env, timeout)

    def write_artifact(self, name: str, content: str | bytes) -> str:
        if self.run_dir is None:
            raise ValueError("artifacts can only be written during a run")
        if not name or name in (".", "..") or any(sep in name for sep in ("/", "\\")):
            raise ValueError(f"invalid artifact name {name!r}")
        folder = self.run_dir / ARTIFACTS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        mode = "xb" if isinstance(content, bytes) else "x"
        try:
            with (folder / name).open(mode) as f:
                f.write(content)
        except FileExistsError as exc:
            # A node rerun after a crash writes the same file again; identical content is fine.
            data = content.encode() if isinstance(content, str) else content
            if (folder / name).read_bytes() != data:
                # No checkpoint ever referenced what a killed attempt of this node wrote.
                if not self._written_by_killed_attempt(folder / name):
                    raise ArtifactExistsError(f"artifact {name!r} already exists") from exc
                (folder / name).write_bytes(data)
        return f"{ARTIFACTS_DIR}/{name}"

    def _written_by_killed_attempt(self, path: Path) -> bool:
        """True if this node's previous attempt was killed and the file was written during it
        (not by another node, earlier, whose write a checkpoint does reference)."""
        if self.config is None:
            return False
        try:
            node = get_config()["metadata"]["langgraph_node"]
        except (RuntimeError, KeyError):
            return False
        conn = db.open_db(self.config.home / "factory.db")
        try:
            previous = db.last_finished_step(conn, self.run_id, node)
        finally:
            conn.close()
        if previous is None or previous[0] != "killed":
            return False
        return path.stat().st_mtime >= previous[1]

    def artifact_path(self, rel: str) -> Path:
        if self.run_dir is None:
            raise ValueError("no run folder outside a run")
        return self.run_dir / rel
