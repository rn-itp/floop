# ABOUTME: Records the commands an executor runs for a run: a `commands` row and a log file that
# ABOUTME: grows as the command prints. Pure helpers: log file name, shortened argv, status.
import re
import shlex
import sqlite3
import threading
from collections.abc import Sequence
from pathlib import Path

from langgraph.config import get_config

from floop import db
from floop.config import Config
from floop.node_state import task_id_from_namespace

COMMANDS_DIR = "commands"
RUNNING = "running"
DONE = "done"
TIMED_OUT = "timed out"
INTERRUPTED = "interrupted"
ARGV_WIDTH = 60
NO_NODE = "-"
HOST = "host"


def log_file_name(seq: int, node: str) -> str:
    """`007-verify.log`: the command's seq (three digits at least) and its node."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", node) or NO_NODE
    return f"{seq:03d}-{safe}.log"


def short_argv(argv: Sequence[str], width: int = ARGV_WIDTH) -> str:
    """The command as a shell would read it, cut to `width` characters (ending in …)."""
    text = shlex.join(argv)
    return text if len(text) <= width else text[: width - 1] + "…"


def command_status(exit_code: int | None, timed_out: bool = False, raised: bool = False) -> str:
    """How a finished command is recorded: any exit code is `done` (the code is stored)."""
    if timed_out:
        return TIMED_OUT
    if raised:
        return INTERRUPTED
    return DONE


def _current_node() -> tuple[str, str | None]:
    """The node and task id the caller runs in; `-` and None outside a node."""
    try:
        meta = get_config()["metadata"]
        return meta["langgraph_node"], task_id_from_namespace(meta.get("langgraph_checkpoint_ns"))
    except (RuntimeError, KeyError):
        return NO_NODE, None


class CommandLog:
    """Where one run's commands are recorded. Each command opens its own DB connection, so
    parallel branches record at the same time."""

    def __init__(self, config: Config, run_id: str, run_dir: Path) -> None:
        self.db_path = config.home / "factory.db"
        self.run_id = run_id
        self.run_dir = run_dir

    def start(self, argv: Sequence[str], cwd: Path, where: str = "local") -> "CommandRecord":
        node, task_id = _current_node()
        conn = db.open_db(self.db_path)
        try:
            seq = db.command_started(conn, self.run_id, node, task_id, list(argv), str(cwd), where)
            rel = f"{COMMANDS_DIR}/{log_file_name(seq, node)}"
            db.command_log_path(conn, self.run_id, seq, rel)
            path = self.run_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            return CommandRecord(conn, self.run_id, seq, path)
        except BaseException:
            conn.close()
            raise


class CommandRecord:
    """One command's row and log file. `write` is safe to call from several threads."""

    def __init__(self, conn: sqlite3.Connection, run_id: str, seq: int, path: Path) -> None:
        self._conn = conn
        self._run_id = run_id
        self.seq = seq
        self.path = path
        self._lock = threading.Lock()
        self._file = path.open("a", encoding="utf-8", errors="replace")

    def write(self, text: str) -> None:
        """Append text to the log and flush, so `tail -f` sees it at once."""
        with self._lock:
            if not self._file.closed:
                self._file.write(text)
                self._file.flush()

    def finish(self, status: str, exit_code: int | None) -> None:
        """Close the log and the row. Display data: a failed write never fails the command."""
        with self._lock:
            self._file.close()
        try:
            db.command_ended(self._conn, self._run_id, self.seq, status, exit_code)
        except sqlite3.Error:
            pass
        finally:
            self._conn.close()
