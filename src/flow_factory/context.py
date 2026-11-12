# ABOUTME: FlowContext is what a flow's build(ctx) receives: the run id, run folder, parsed args,
# ABOUTME: the agent runner (ctx.agent) and write-once artifacts stored relative to the run folder.
from dataclasses import dataclass
from pathlib import Path

from langgraph.config import get_config
from pydantic import BaseModel

from flow_factory import db
from flow_factory.agents.runner import AgentRunner
from flow_factory.config import Config
from flow_factory.executor import Executor, executor_for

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

    def executor(self, isolation: str) -> Executor:
        """The executor for deterministic steps (tests, git), from an isolation profile name."""
        if self.config is None:
            raise ValueError("executors are only available during a run")
        return executor_for(self.config, isolation)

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
                # No checkpoint ever referenced what a killed attempt wrote.
                if not self._previous_attempt_killed():
                    raise ArtifactExistsError(f"artifact {name!r} already exists") from exc
                (folder / name).write_bytes(data)
        return f"{ARTIFACTS_DIR}/{name}"

    def _previous_attempt_killed(self) -> bool:
        if self.config is None:
            return False
        try:
            node = get_config()["metadata"]["langgraph_node"]
        except (RuntimeError, KeyError):
            return False
        conn = db.open_db(self.config.home / "factory.db")
        try:
            return db.last_finished_step_status(conn, self.run_id, node) == "killed"
        finally:
            conn.close()

    def artifact_path(self, rel: str) -> Path:
        if self.run_dir is None:
            raise ValueError("no run folder outside a run")
        return self.run_dir / rel
