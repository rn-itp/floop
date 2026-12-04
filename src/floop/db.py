# ABOUTME: The factory database (factory.db): one row per run, executed step, agent call, command.
# ABOUTME: LangGraph's checkpoint tables live in the same file, created by its SqliteSaver.
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

# How long a connection waits for another process that holds the database.
DB_TIMEOUT_S = 30.0
DB_NAME = "factory.db"

# The tables as of schema version 1. Never edit them: a later change is a new migration step.
_V1_TABLES = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    flow TEXT NOT NULL,
    flow_dir TEXT NOT NULL,
    flow_hash TEXT NOT NULL,
    args_json TEXT NOT NULL,
    status TEXT NOT NULL,
    pid INTEGER,
    heartbeat_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    error TEXT,
    alias TEXT
);
CREATE TABLE IF NOT EXISTS steps (
    run_id TEXT NOT NULL REFERENCES runs(id),
    seq INTEGER NOT NULL,
    node TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL,
    status TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS calls (
    run_id TEXT NOT NULL REFERENCES runs(id),
    seq INTEGER NOT NULL,
    node TEXT NOT NULL,
    round INTEGER,
    role TEXT NOT NULL,
    session_id TEXT NOT NULL,
    resumed INTEGER NOT NULL,
    pid INTEGER,
    started_at REAL NOT NULL,
    ended_at REAL,
    status TEXT NOT NULL,
    exit_code INTEGER,
    cost_usd REAL,
    num_turns INTEGER,
    permission_denials TEXT,
    error TEXT,
    last_event_at REAL,
    last_event TEXT,
    kind TEXT NOT NULL DEFAULT 'call',
    context_tokens INTEGER,
    PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS run_sandboxes (
    run_id TEXT NOT NULL REFERENCES runs(id),
    name TEXT NOT NULL,
    PRIMARY KEY (run_id, name)
);
CREATE TABLE IF NOT EXISTS commands (
    run_id TEXT NOT NULL REFERENCES runs(id),
    seq INTEGER NOT NULL,
    node TEXT NOT NULL,
    task_id TEXT,
    argv TEXT NOT NULL,
    cwd TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL,
    status TEXT NOT NULL,
    exit_code INTEGER,
    log TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, seq)
)
"""
# Columns a file from before schema versions may lack: (table, column, type), in the order they
# were added. Version 1 adds the missing ones.
_V1_ADDED_COLUMNS = [
    ("calls", "last_event_at", "REAL"),
    ("calls", "last_event", "TEXT"),
    ("calls", "kind", "TEXT NOT NULL DEFAULT 'call'"),
    ("calls", "context_tokens", "INTEGER"),
    ("calls", "kill_ref", "TEXT"),
    ("runs", "alias", "TEXT"),
    ("steps", "task_id", "TEXT"),
    ("calls", "task_id", "TEXT"),
    ("runs", "sleep_requested_at", "REAL"),
    ("calls", "cwd", "TEXT"),
    ("calls", "workspace", "TEXT"),
    ("commands", "where_run", "TEXT NOT NULL DEFAULT 'local'"),
]


def _to_v1(conn: sqlite3.Connection) -> None:
    """From a new file, or any shape factory.db had before schema versions (user_version 0)."""
    for statement in _V1_TABLES.split(";"):
        conn.execute(statement)
    for table, column, kind in _V1_ADDED_COLUMNS:
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    # SQLite allows many NULLs in a unique index: runs from before aliases simply have none.
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS runs_alias ON runs (alias)")


# The schema migrations in order: step i takes a database from user_version i to i + 1. Only
# ever append a step; never change one that shipped.
MIGRATIONS = [_to_v1]
SCHEMA_VERSION = len(MIGRATIONS)


class SchemaTooNewError(Exception):
    """factory.db was written by a newer floop."""


class AliasTakenError(Exception):
    """Another run already has the alias."""

    def __init__(self, alias: str, run_id: str | None):
        self.alias = alias
        self.run_id = run_id
        super().__init__(f"alias {alias} is taken by run {run_id}; choose another with --alias")


@dataclass
class RunRow:
    id: str
    flow: str
    flow_dir: Path
    flow_hash: str
    args_json: str
    status: str
    pid: int | None
    heartbeat_at: float | None
    created_at: float
    updated_at: float
    error: str | None
    alias: str | None = None


@dataclass
class StepRow:
    run_id: str
    seq: int
    node: str
    started_at: float
    ended_at: float | None
    status: str
    task_id: str | None = None
    """LangGraph's task id of the node execution; shared by a failed attempt and its rerun, and
    by a gate's waiting row and the rerun that answers it."""


@dataclass
class CallRow:
    run_id: str
    seq: int
    node: str
    round: int | None
    role: str
    session_id: str
    resumed: bool
    pid: int | None
    started_at: float
    ended_at: float | None
    status: str
    exit_code: int | None
    cost_usd: float | None
    num_turns: int | None
    permission_denials: list | None
    error: str | None
    last_event_at: float | None
    last_event: str | None
    kind: str
    """`call`, or `compact` for a compaction of the session."""
    context_tokens: int | None
    kill_ref: dict | None = None
    """What the executor needs, besides the pid, to kill a leftover of this call (sbx)."""
    task_id: str | None = None
    """The task id of the node execution that made the call (same as its step's)."""
    cwd: str | None = None
    workspace: str | None = None
    """The host folder the executor mounted; with cwd, what a later compaction needs."""


def db_file(home: Path) -> Path:
    """The factory database of the floop home `home`."""
    return home / DB_NAME


def open_db(path: Path, timeout: float = DB_TIMEOUT_S) -> sqlite3.Connection:
    """A connection in autocommit mode, usable from any thread, on a database migrated to
    SCHEMA_VERSION. It waits up to `timeout` seconds for another process's lock. The caller
    closes it; `connect` does that for a block."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=timeout)
    try:
        _use_wal(conn)
        migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _use_wal(conn: sqlite3.Connection) -> None:
    """Switch the file to WAL (it stays so). The switch fails at once, without waiting, while
    another process makes the same switch: it is retried until DB_TIMEOUT_S."""
    deadline = time.monotonic() + DB_TIMEOUT_S
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


@contextmanager
def connect(path: Path, timeout: float = DB_TIMEOUT_S) -> Iterator[sqlite3.Connection]:
    """open_db for the duration of a block; the connection is closed after it."""
    conn = open_db(path, timeout)
    try:
        yield conn
    finally:
        conn.close()


def migrate(conn: sqlite3.Connection) -> None:
    """Run the migration steps the database still needs, in one write transaction: a second
    process opening the same old file waits, then finds it migrated."""
    if _schema_version(conn) == SCHEMA_VERSION:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        version = _schema_version(conn)
        if version > SCHEMA_VERSION:
            raise SchemaTooNewError(
                f"factory.db has schema version {version}; this floop knows up to "
                f"{SCHEMA_VERSION}. Update floop."
            )
        for step in MIGRATIONS[version:]:
            step(conn)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


_RUN_COLUMNS = (
    "id, flow, flow_dir, flow_hash, args_json, status, pid, heartbeat_at, created_at, "
    "updated_at, error, alias"
)


def _run_from_row(row: tuple) -> RunRow:
    values = list(row)
    values[2] = Path(values[2])
    return RunRow(*values)


def create_run(conn: sqlite3.Connection, row: RunRow) -> None:
    """Insert the run. A taken alias raises AliasTakenError (the unique index decides, so two
    processes inserting the same alias cannot both win); any other conflict propagates."""
    try:
        _insert_run(conn, row)
    except sqlite3.IntegrityError:
        holder = None if row.alias is None else get_run_by_alias(conn, row.alias)
        if holder is None or row.alias is None:
            raise
        raise AliasTakenError(row.alias, holder.id) from None


def _insert_run(conn: sqlite3.Connection, row: RunRow) -> None:
    conn.execute(
        f"INSERT INTO runs ({_RUN_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            row.id,
            row.flow,
            str(row.flow_dir),
            row.flow_hash,
            row.args_json,
            row.status,
            row.pid,
            row.heartbeat_at,
            row.created_at,
            row.updated_at,
            row.error,
            row.alias,
        ),
    )


def get_run_by_alias(conn: sqlite3.Connection, alias: str) -> RunRow | None:
    row = conn.execute(
        f"SELECT {_RUN_COLUMNS} FROM runs WHERE alias = ?", (alias.lower(),)
    ).fetchone()
    return _run_from_row(row) if row else None


def resolve_run(conn: sqlite3.Connection, ref: str) -> RunRow | None:
    """The run whose id is `ref`, else the run whose alias is `ref` (any case)."""
    return get_run(conn, ref) or get_run_by_alias(conn, ref)


def get_run(conn: sqlite3.Connection, run_id: str) -> RunRow | None:
    row = conn.execute(f"SELECT {_RUN_COLUMNS} FROM runs WHERE id = ?", (run_id,)).fetchone()
    return _run_from_row(row) if row else None


def list_runs(conn: sqlite3.Connection) -> list[RunRow]:
    rows = conn.execute(f"SELECT {_RUN_COLUMNS} FROM runs ORDER BY created_at DESC").fetchall()
    return [_run_from_row(r) for r in rows]


# A write made by the process `pid` that drives the run (None: by anyone) does nothing once
# another process claimed the run: (pid, pid) are its parameters.
_OWNS_RUN = "(? IS NULL OR pid = ?)"
_RUN_OWNED_BY = "(? IS NULL OR EXISTS (SELECT 1 FROM runs WHERE id = ? AND pid = ?))"


def set_status(
    conn: sqlite3.Connection,
    run_id: str,
    status: str,
    error: str | None = None,
    pid: int | None = None,
) -> bool:
    """False if the run is gone or the process `pid` no longer drives it."""
    cursor = conn.execute(
        "UPDATE runs SET status = ?, error = ?, updated_at = ?, sleep_requested_at = NULL "
        f"WHERE id = ? AND {_OWNS_RUN}",
        (status, error, time.time(), run_id, pid, pid),
    )
    return cursor.rowcount == 1


def set_flow_hash(conn: sqlite3.Connection, run_id: str, flow_hash: str) -> None:
    """Store the flow hash the user accepted; nothing else on the run changes."""
    conn.execute("UPDATE runs SET flow_hash = ? WHERE id = ?", (flow_hash, run_id))


def claim_run(
    conn: sqlite3.Connection,
    run_id: str,
    pid: int,
    expected_status: str,
    expected_pid: int | None,
) -> bool:
    """Atomically take a run over for this process; False if another process got there first."""
    now = time.time()
    cursor = conn.execute(
        "UPDATE runs SET status = 'running', pid = ?, heartbeat_at = ?, updated_at = ?, "
        "error = NULL, sleep_requested_at = NULL WHERE id = ? AND status = ? AND pid IS ?",
        (pid, now, now, run_id, expected_status, expected_pid),
    )
    return cursor.rowcount == 1


def request_sleep(conn: sqlite3.Connection, run_id: str) -> bool:
    """Ask a running run to go to sleep (its own process does the stopping); False if the run
    is not running."""
    cursor = conn.execute(
        "UPDATE runs SET sleep_requested_at = ? WHERE id = ? AND status = 'running'",
        (time.time(), run_id),
    )
    return cursor.rowcount == 1


def sleep_requested(conn: sqlite3.Connection, run_id: str) -> bool:
    row = conn.execute("SELECT sleep_requested_at FROM runs WHERE id = ?", (run_id,)).fetchone()
    return row is not None and row[0] is not None


def drives_run(conn: sqlite3.Connection, run_id: str, pid: int) -> bool:
    """True if the process `pid` is the one that claimed the run last."""
    row = conn.execute("SELECT pid FROM runs WHERE id = ?", (run_id,)).fetchone()
    return row is not None and row[0] == pid


def heartbeat(conn: sqlite3.Connection, run_id: str, pid: int | None = None) -> bool:
    """False if the run is gone or the process `pid` no longer drives it."""
    cursor = conn.execute(
        f"UPDATE runs SET heartbeat_at = ? WHERE id = ? AND {_OWNS_RUN}",
        (time.time(), run_id, pid, pid),
    )
    return cursor.rowcount == 1


def step_started(
    conn: sqlite3.Connection,
    run_id: str,
    node: str,
    task_id: str | None = None,
    pid: int | None = None,
) -> int | None:
    """The new step's seq within the run; None (and no row) if the process `pid` no longer
    drives the run."""
    row = conn.execute(
        "INSERT INTO steps (run_id, seq, node, started_at, status, task_id) "
        "SELECT ?, next, ?, ?, 'running', ? FROM "
        "(SELECT COALESCE(MAX(seq), 0) + 1 AS next FROM steps WHERE run_id = ?) "
        f"WHERE {_RUN_OWNED_BY} RETURNING seq",
        (run_id, node, time.time(), task_id, run_id, pid, run_id, pid),
    ).fetchone()
    return None if row is None else row[0]


def step_ended(
    conn: sqlite3.Connection, run_id: str, seq: int, status: str, pid: int | None = None
) -> None:
    conn.execute(
        "UPDATE steps SET ended_at = ?, status = ? WHERE run_id = ? AND seq = ? AND "
        f"{_RUN_OWNED_BY}",
        (time.time(), status, run_id, seq, pid, run_id, pid),
    )


def list_steps(conn: sqlite3.Connection, run_id: str) -> list[StepRow]:
    rows = conn.execute(
        "SELECT run_id, seq, node, started_at, ended_at, status, task_id FROM steps "
        "WHERE run_id = ? ORDER BY seq",
        (run_id,),
    ).fetchall()
    return [StepRow(*r) for r in rows]


def list_all_steps(conn: sqlite3.Connection) -> list[StepRow]:
    """Every run's step rows, by run id then seq."""
    rows = conn.execute(
        "SELECT run_id, seq, node, started_at, ended_at, status, task_id FROM steps "
        "ORDER BY run_id, seq"
    ).fetchall()
    return [StepRow(*r) for r in rows]


def last_finished_step(
    conn: sqlite3.Connection, run_id: str, node: str
) -> tuple[str, float] | None:
    """(status, started_at) of the node's latest step row that is not still running."""
    row = conn.execute(
        "SELECT status, started_at FROM steps WHERE run_id = ? AND node = ? AND "
        "status != 'running' ORDER BY seq DESC LIMIT 1",
        (run_id, node),
    ).fetchone()
    return (row[0], row[1]) if row else None


def close_open_steps(conn: sqlite3.Connection, run_id: str, status: str) -> None:
    conn.execute(
        "UPDATE steps SET ended_at = ?, status = ? WHERE run_id = ? AND status = 'running'",
        (time.time(), status, run_id),
    )


_CALL_COLUMNS = (
    "run_id, seq, node, round, role, session_id, resumed, pid, started_at, ended_at, status, "
    "exit_code, cost_usd, num_turns, permission_denials, error, last_event_at, last_event, kind, "
    "context_tokens, kill_ref, task_id, cwd, workspace"
)


def _call_from_row(row: tuple) -> CallRow:
    values = list(row)
    values[6] = bool(values[6])
    values[14] = None if values[14] is None else json.loads(values[14])
    values[20] = None if values[20] is None else json.loads(values[20])
    return CallRow(*values)


def call_started(
    conn: sqlite3.Connection,
    run_id: str,
    node: str,
    round: int | None,
    role: str,
    session_id: str,
    resumed: bool,
    kind: str = "call",
    task_id: str | None = None,
    cwd: str | None = None,
    workspace: str | None = None,
) -> int:
    """Record an agent call before its process starts; returns its seq within the run."""
    # One statement, so parallel nodes sharing a connection never get the same seq.
    (seq,) = conn.execute(
        "INSERT INTO calls (run_id, seq, node, round, role, session_id, resumed, started_at, "
        "status, kind, task_id, cwd, workspace) SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ?, "
        "?, ?, 'running', ?, ?, ?, ? FROM calls WHERE run_id = ? RETURNING seq",
        (
            run_id,
            node,
            round,
            role,
            session_id,
            int(resumed),
            time.time(),
            kind,
            task_id,
            cwd,
            workspace,
            run_id,
        ),
    ).fetchone()
    return seq


def call_pid(
    conn: sqlite3.Connection, run_id: str, seq: int, pid: int, kill_ref: dict | None = None
) -> None:
    conn.execute(
        "UPDATE calls SET pid = ?, kill_ref = ? WHERE run_id = ? AND seq = ?",
        (pid, None if kill_ref is None else json.dumps(kill_ref), run_id, seq),
    )


def call_ended(
    conn: sqlite3.Connection,
    run_id: str,
    seq: int,
    status: str,
    exit_code: int | None,
    session_id: str | None,
    cost_usd: float | None,
    num_turns: int | None,
    permission_denials: list | None,
    error: str | None,
    context_tokens: int | None = None,
) -> None:
    """Close a call. A None session_id keeps the one recorded at the start. A call already
    closed (marked interrupted when its run stopped) stays as it is."""
    conn.execute(
        "UPDATE calls SET ended_at = ?, status = ?, exit_code = ?, "
        "session_id = COALESCE(?, session_id), cost_usd = ?, num_turns = ?, "
        "permission_denials = ?, error = ?, context_tokens = ? WHERE run_id = ? AND seq = ? "
        "AND status = 'running'",
        (
            time.time(),
            status,
            exit_code,
            session_id,
            cost_usd,
            num_turns,
            None if permission_denials is None else json.dumps(permission_denials),
            error,
            context_tokens,
            run_id,
            seq,
        ),
    )


def call_activity(conn: sqlite3.Connection, run_id: str, seq: int, at: float, label: str) -> None:
    conn.execute(
        "UPDATE calls SET last_event_at = ?, last_event = ? WHERE run_id = ? AND seq = ?",
        (at, label, run_id, seq),
    )


def close_open_calls(
    conn: sqlite3.Connection, run_id: str, pid: int | None = None
) -> list[CallRow]:
    """Mark the run's unfinished calls `interrupted` (their process died with the run); returns
    them (now interrupted), so the caller can kill leftover processes. None are closed if the
    process `pid` no longer drives the run."""
    rows = conn.execute(
        "UPDATE calls SET status = 'interrupted', ended_at = ? WHERE run_id = ? AND "
        f"status = 'running' AND {_RUN_OWNED_BY} RETURNING {_CALL_COLUMNS}",
        (time.time(), run_id, pid, run_id, pid),
    ).fetchall()
    return sorted((_call_from_row(r) for r in rows), key=lambda c: c.seq)


def calls_for(
    conn: sqlite3.Connection, run_id: str, node: str, round: int | None, role: str, kind: str
) -> list[CallRow]:
    """The run's calls of one role in one node and round, oldest first."""
    rows = conn.execute(
        f"SELECT {_CALL_COLUMNS} FROM calls WHERE run_id = ? AND node = ? AND round IS ? AND "
        "role = ? AND kind = ? ORDER BY seq",
        (run_id, node, round, role, kind),
    ).fetchall()
    return [_call_from_row(r) for r in rows]


def session_context_tokens(conn: sqlite3.Connection, run_id: str, session_id: str) -> int | None:
    """The context size the session's latest finished call reported, if any."""
    row = conn.execute(
        "SELECT context_tokens FROM calls WHERE run_id = ? AND session_id = ? AND status = 'done' "
        "AND context_tokens IS NOT NULL ORDER BY seq DESC LIMIT 1",
        (run_id, session_id),
    ).fetchone()
    return row[0] if row else None


def last_call_kind(conn: sqlite3.Connection, run_id: str, session_id: str) -> str | None:
    """The kind (`call` or `compact`) of the session's latest finished call, if any."""
    row = conn.execute(
        "SELECT kind FROM calls WHERE run_id = ? AND session_id = ? AND status = 'done' "
        "ORDER BY seq DESC LIMIT 1",
        (run_id, session_id),
    ).fetchone()
    return row[0] if row else None


def get_call(conn: sqlite3.Connection, run_id: str, seq: int) -> CallRow | None:
    row = conn.execute(
        f"SELECT {_CALL_COLUMNS} FROM calls WHERE run_id = ? AND seq = ?", (run_id, seq)
    ).fetchone()
    return _call_from_row(row) if row else None


def list_calls(conn: sqlite3.Connection, run_id: str) -> list[CallRow]:
    rows = conn.execute(
        f"SELECT {_CALL_COLUMNS} FROM calls WHERE run_id = ? ORDER BY seq", (run_id,)
    ).fetchall()
    return [_call_from_row(r) for r in rows]


def list_all_calls(conn: sqlite3.Connection) -> list[CallRow]:
    """Every run's calls, by run id then seq."""
    rows = conn.execute(f"SELECT {_CALL_COLUMNS} FROM calls ORDER BY run_id, seq").fetchall()
    return [_call_from_row(r) for r in rows]


@dataclass
class CommandRow:
    run_id: str
    seq: int
    node: str
    task_id: str | None
    argv: list[str]
    cwd: str
    started_at: float
    ended_at: float | None
    status: str
    exit_code: int | None
    log: str
    """The log file, relative to the run folder."""
    where: str = "local"
    """`host` for a trusted host tool, else the sandbox name or `local`."""


_COMMAND_COLUMNS = (
    "run_id, seq, node, task_id, argv, cwd, started_at, ended_at, status, exit_code, log, where_run"
)


def command_started(
    conn: sqlite3.Connection,
    run_id: str,
    node: str,
    task_id: str | None,
    argv: list[str],
    cwd: str,
    where: str = "local",
) -> int:
    """Record a command before it starts; returns its seq within the run."""
    (seq,) = conn.execute(
        "INSERT INTO commands "
        "(run_id, seq, node, task_id, argv, cwd, started_at, status, where_run) "
        "SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ?, ?, 'running', ? FROM commands "
        "WHERE run_id = ? RETURNING seq",
        (run_id, node, task_id, json.dumps(argv), cwd, time.time(), where, run_id),
    ).fetchone()
    return seq


def command_log_path(conn: sqlite3.Connection, run_id: str, seq: int, log: str) -> None:
    conn.execute("UPDATE commands SET log = ? WHERE run_id = ? AND seq = ?", (log, run_id, seq))


def command_ended(
    conn: sqlite3.Connection, run_id: str, seq: int, status: str, exit_code: int | None
) -> None:
    # A command already closed (marked interrupted when its run stopped) stays as it is.
    conn.execute(
        "UPDATE commands SET ended_at = ?, status = ?, exit_code = ? WHERE run_id = ? AND seq = ? "
        "AND status = 'running'",
        (time.time(), status, exit_code, run_id, seq),
    )


def close_open_commands(conn: sqlite3.Connection, run_id: str, pid: int | None = None) -> None:
    """Mark the run's unfinished commands `interrupted` (their process died with the run);
    nothing if the process `pid` no longer drives the run."""
    conn.execute(
        "UPDATE commands SET ended_at = ?, status = 'interrupted' WHERE run_id = ? AND "
        f"status = 'running' AND {_RUN_OWNED_BY}",
        (time.time(), run_id, pid, run_id, pid),
    )


def list_commands(
    conn: sqlite3.Connection, run_id: str, task_id: str | None = None
) -> list[CommandRow]:
    """The run's commands in order; only those of one node execution when `task_id` is given."""
    sql = f"SELECT {_COMMAND_COLUMNS} FROM commands WHERE run_id = ?"
    params: list = [run_id]
    if task_id is not None:
        sql += " AND task_id = ?"
        params.append(task_id)
    rows = conn.execute(sql + " ORDER BY seq", params).fetchall()
    return [CommandRow(*r[:4], json.loads(r[4]), *r[5:]) for r in rows]


def record_sandbox(conn: sqlite3.Connection, run_id: str, name: str) -> None:
    """Note that the run uses the sandbox `name` (once per run and name)."""
    conn.execute("INSERT OR IGNORE INTO run_sandboxes (run_id, name) VALUES (?, ?)", (run_id, name))


def list_run_sandboxes(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """Every (run_id, sandbox name) row."""
    rows = conn.execute("SELECT run_id, name FROM run_sandboxes ORDER BY run_id, name").fetchall()
    return [(r[0], r[1]) for r in rows]


def delete_run(conn: sqlite3.Connection, run_id: str) -> None:
    """Remove the run's rows from `calls`, `commands`, `steps`, `run_sandboxes` and `runs` (not
    LangGraph's checkpoints)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        for table in ("calls", "commands", "steps", "run_sandboxes"):
            conn.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
