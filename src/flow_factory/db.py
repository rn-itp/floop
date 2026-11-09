# ABOUTME: The factory database (factory.db): one row per run and one row per executed step.
# ABOUTME: LangGraph's checkpoint tables live in the same file, created by its SqliteSaver.
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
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
    error TEXT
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
"""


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


@dataclass
class StepRow:
    run_id: str
    seq: int
    node: str
    started_at: float
    ended_at: float | None
    status: str


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


_RUN_COLUMNS = (
    "id, flow, flow_dir, flow_hash, args_json, status, pid, heartbeat_at, created_at, "
    "updated_at, error"
)


def _run_from_row(row: tuple) -> RunRow:
    values = list(row)
    values[2] = Path(values[2])
    return RunRow(*values)


def create_run(conn: sqlite3.Connection, row: RunRow) -> None:
    conn.execute(
        f"INSERT INTO runs ({_RUN_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
        ),
    )


def get_run(conn: sqlite3.Connection, run_id: str) -> RunRow | None:
    row = conn.execute(f"SELECT {_RUN_COLUMNS} FROM runs WHERE id = ?", (run_id,)).fetchone()
    return _run_from_row(row) if row else None


def list_runs(conn: sqlite3.Connection) -> list[RunRow]:
    rows = conn.execute(f"SELECT {_RUN_COLUMNS} FROM runs ORDER BY created_at DESC").fetchall()
    return [_run_from_row(r) for r in rows]


def set_status(
    conn: sqlite3.Connection, run_id: str, status: str, error: str | None = None
) -> None:
    conn.execute(
        "UPDATE runs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
        (status, error, time.time(), run_id),
    )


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
        "error = NULL WHERE id = ? AND status = ? AND pid IS ?",
        (pid, now, now, run_id, expected_status, expected_pid),
    )
    return cursor.rowcount == 1


def heartbeat(conn: sqlite3.Connection, run_id: str) -> None:
    conn.execute("UPDATE runs SET heartbeat_at = ? WHERE id = ?", (time.time(), run_id))


def step_started(conn: sqlite3.Connection, run_id: str, node: str) -> int:
    (last,) = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM steps WHERE run_id = ?", (run_id,)
    ).fetchone()
    seq = last + 1
    conn.execute(
        "INSERT INTO steps (run_id, seq, node, started_at, status) VALUES (?, ?, ?, ?, 'running')",
        (run_id, seq, node, time.time()),
    )
    return seq


def step_ended(conn: sqlite3.Connection, run_id: str, seq: int, status: str) -> None:
    conn.execute(
        "UPDATE steps SET ended_at = ?, status = ? WHERE run_id = ? AND seq = ?",
        (time.time(), status, run_id, seq),
    )


def list_steps(conn: sqlite3.Connection, run_id: str) -> list[StepRow]:
    rows = conn.execute(
        "SELECT run_id, seq, node, started_at, ended_at, status FROM steps "
        "WHERE run_id = ? ORDER BY seq",
        (run_id,),
    ).fetchall()
    return [StepRow(*r) for r in rows]


def close_open_steps(conn: sqlite3.Connection, run_id: str, status: str) -> None:
    conn.execute(
        "UPDATE steps SET ended_at = ?, status = ? WHERE run_id = ? AND status = 'running'",
        (time.time(), status, run_id),
    )
