# ABOUTME: Integration tests for the factory database (runs and steps tables) on a real SQLite
# ABOUTME: file: round trips, ordering, step sequence numbers and persistence across reopen.
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from floop import db

pytestmark = pytest.mark.integration


def make_run(run_id: str, created_at: float, alias: str | None = None) -> db.RunRow:
    return db.RunRow(
        id=run_id,
        flow="toy",
        flow_dir=Path("/flows/toy"),
        flow_hash="abc",
        args_json='{"rounds": 2}',
        status="running",
        pid=None,
        heartbeat_at=None,
        created_at=created_at,
        updated_at=created_at,
        error=None,
        alias=alias,
    )


def test_create_and_get_round_trip(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    row = make_run("toy-1", 100.0)
    db.create_run(conn, row)
    assert db.get_run(conn, "toy-1") == row
    assert db.get_run(conn, "missing") is None


def test_list_runs_newest_first(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("old", 1.0))
    db.create_run(conn, make_run("new", 2.0))
    assert [r.id for r in db.list_runs(conn)] == ["new", "old"]


def test_status_claim_and_heartbeat(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    assert db.claim_run(conn, "r", pid=1234, expected_status="running", expected_pid=None)
    run = db.get_run(conn, "r")
    assert (run.status, run.pid) == ("running", 1234)
    assert run.heartbeat_at is not None
    before = run.heartbeat_at
    time.sleep(0.01)
    db.heartbeat(conn, "r")
    assert db.get_run(conn, "r").heartbeat_at > before
    db.set_status(conn, "r", "failed", error="boom")
    run = db.get_run(conn, "r")
    assert (run.status, run.error) == ("failed", "boom")


def test_steps_get_increasing_seq(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    first = db.step_started(conn, "r", "start")
    second = db.step_started(conn, "r", "step")
    db.step_ended(conn, "r", first, "done")
    assert second == first + 1
    steps = db.list_steps(conn, "r")
    assert [(s.seq, s.node, s.status) for s in steps] == [
        (first, "start", "done"),
        (second, "step", "running"),
    ]
    assert steps[0].ended_at is not None
    assert steps[1].ended_at is None


def test_data_survives_reopen(tmp_path):
    path = tmp_path / "factory.db"
    conn = db.open_db(path)
    db.create_run(conn, make_run("r", 1.0))
    conn.close()
    assert db.get_run(db.open_db(path), "r") is not None


def test_close_open_steps(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    done = db.step_started(conn, "r", "start")
    db.step_ended(conn, "r", done, "done")
    db.step_started(conn, "r", "step")
    db.close_open_steps(conn, "r", "killed")
    assert [s.status for s in db.list_steps(conn, "r")] == ["done", "killed"]
    assert all(s.ended_at is not None for s in db.list_steps(conn, "r"))


def test_a_process_that_lost_the_run_changes_neither_the_run_nor_its_steps(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    assert db.claim_run(conn, "r", pid=100, expected_status="running", expected_pid=None)
    seq = db.step_started(conn, "r", "start", pid=100)
    assert db.heartbeat(conn, "r", pid=100)
    assert db.claim_run(conn, "r", pid=200, expected_status="running", expected_pid=100)
    before = (db.get_run(conn, "r"), db.list_steps(conn, "r"))
    assert not db.heartbeat(conn, "r", pid=100)
    assert not db.set_status(conn, "r", "failed", error="lost", pid=100)
    db.step_ended(conn, "r", seq, "failed", pid=100)
    assert db.step_started(conn, "r", "next", pid=100) is None
    assert (db.get_run(conn, "r"), db.list_steps(conn, "r")) == before
    assert db.set_status(conn, "r", "done", pid=200)
    db.step_ended(conn, "r", seq, "done", pid=200)
    assert db.list_steps(conn, "r")[0].status == "done"


def test_claim_is_compare_and_set(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    row = make_run("r", 1.0)
    row.status = "waiting"
    row.pid = 7
    db.create_run(conn, row)
    assert db.claim_run(conn, "r", pid=100, expected_status="waiting", expected_pid=7)
    assert not db.claim_run(conn, "r", pid=200, expected_status="waiting", expected_pid=7)
    assert db.get_run(conn, "r").pid == 100


def test_call_lifecycle(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    seq = db.call_started(conn, "r", "implement", 2, "implementer", "sid-1", resumed=False)
    call = db.get_call(conn, "r", seq)
    assert (call.seq, call.node, call.round, call.role) == (1, "implement", 2, "implementer")
    assert (call.session_id, call.resumed, call.status, call.pid) == (
        "sid-1",
        False,
        "running",
        None,
    )
    db.call_pid(conn, "r", seq, 4321)
    db.call_ended(
        conn,
        "r",
        seq,
        status="done",
        exit_code=0,
        session_id="sid-2",
        cost_usd=0.01,
        num_turns=3,
        permission_denials=[{"tool_name": "Write"}],
        error=None,
    )
    call = db.get_call(conn, "r", seq)
    assert (call.pid, call.status, call.exit_code, call.session_id) == (4321, "done", 0, "sid-2")
    assert (call.cost_usd, call.num_turns) == (0.01, 3)
    assert call.permission_denials == [{"tool_name": "Write"}]
    assert call.ended_at is not None and call.started_at <= call.ended_at


def test_calls_numbered_per_run(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("a", 1.0))
    db.create_run(conn, make_run("b", 1.0))
    db.call_started(conn, "a", "x", None, "r", "s1", resumed=False)
    db.call_started(conn, "a", "y", None, "r", "s1", resumed=True)
    db.call_started(conn, "b", "x", None, "r", "s2", resumed=False)
    assert [(c.seq, c.node, c.resumed) for c in db.list_calls(conn, "a")] == [
        (1, "x", False),
        (2, "y", True),
    ]
    assert [c.seq for c in db.list_calls(conn, "b")] == [1]
    assert db.get_call(conn, "a", 9) is None


def test_concurrent_calls_get_distinct_seqs(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))

    def start_many():
        # Like parallel nodes: each thread has its own connection to the same file.
        own = db.open_db(tmp_path / "factory.db")
        for _ in range(25):
            db.call_started(own, "r", "n", None, "role", "s", resumed=False)
        own.close()

    threads = [threading.Thread(target=start_many) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [c.seq for c in db.list_calls(conn, "r")] == list(range(1, 101))


def test_call_activity_is_recorded(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    seq = db.call_started(conn, "r", "n", None, "role", "s", resumed=False)
    assert db.get_call(conn, "r", seq).last_event is None
    db.call_activity(conn, "r", seq, 123.0, "Bash: mvn test")
    call = db.get_call(conn, "r", seq)
    assert (call.last_event_at, call.last_event) == (123.0, "Bash: mvn test")


def test_open_db_adds_activity_columns_to_an_older_calls_table(tmp_path):
    path = tmp_path / "factory.db"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE calls (run_id TEXT NOT NULL, seq INTEGER NOT NULL, node TEXT NOT NULL, "
        "round INTEGER, role TEXT NOT NULL, session_id TEXT NOT NULL, resumed INTEGER NOT NULL, "
        "pid INTEGER, started_at REAL NOT NULL, ended_at REAL, status TEXT NOT NULL, "
        "exit_code INTEGER, cost_usd REAL, num_turns INTEGER, permission_denials TEXT, "
        "error TEXT, PRIMARY KEY (run_id, seq));"
        "INSERT INTO calls (run_id, seq, node, role, session_id, resumed, started_at, status) "
        "VALUES ('r', 1, 'n', 'role', 's', 0, 1.0, 'done');"
    )
    old.close()
    conn = db.open_db(path)
    call = db.get_call(conn, "r", 1)
    assert (call.last_event, call.kind, call.context_tokens) == (None, "call", None)
    db.call_activity(conn, "r", 1, 5.0, "finished")
    assert db.get_call(conn, "r", 1).last_event == "finished"


def test_call_kind_and_context_tokens(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    first = db.call_started(conn, "r", "n", None, "role", "s", resumed=False)
    second = db.call_started(conn, "r", "n", None, "role", "s", resumed=True, kind="compact")
    db.call_ended(conn, "r", second, "done", 0, None, 0.0, 1, [], None, context_tokens=9327)
    calls = db.list_calls(conn, "r")
    assert [(c.seq, c.kind) for c in calls] == [(first, "call"), (second, "compact")]
    assert calls[1].context_tokens == 9327 and calls[0].context_tokens is None


def test_close_open_calls_marks_them_interrupted(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    done = db.call_started(conn, "r", "n", None, "role", "s", resumed=False)
    db.call_ended(conn, "r", done, "done", 0, None, 0.0, 1, [], None)
    open_seq = db.call_started(conn, "r", "n", None, "role", "s", resumed=False)
    db.call_pid(conn, "r", open_seq, 4242)
    closed = db.close_open_calls(conn, "r")
    assert [(c.seq, c.pid, c.kill_ref) for c in closed] == [(open_seq, 4242, None)]
    statuses = [(c.status, c.ended_at is not None) for c in db.list_calls(conn, "r")]
    assert statuses == [("done", True), ("interrupted", True)]


def test_call_pid_stores_the_executor_kill_ref(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    seq = db.call_started(conn, "r", "n", None, "role", "s", resumed=False)
    ref = {"executor": "sbx", "sandbox": "floop-x", "tag": "t1"}
    db.call_pid(conn, "r", seq, 4242, kill_ref=ref)
    assert db.get_call(conn, "r", seq).kill_ref == ref


def test_run_sandboxes_are_recorded_once_per_run_and_name_and_removed_with_the_run(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    for run_id in ("a", "b"):
        db.create_run(conn, make_run(run_id, 1.0))
    db.record_sandbox(conn, "a", "floop-x")
    db.record_sandbox(conn, "a", "floop-x")
    db.record_sandbox(conn, "a", "floop-y")
    db.record_sandbox(conn, "b", "floop-x")
    assert db.list_run_sandboxes(conn) == [("a", "floop-x"), ("a", "floop-y"), ("b", "floop-x")]
    db.delete_run(conn, "a")
    assert db.list_run_sandboxes(conn) == [("b", "floop-x")]


def test_alias_is_stored_and_found_by_alias_and_by_id(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    row = make_run("toy-1", 1.0, alias="ff-11")
    db.create_run(conn, row)
    assert db.get_run(conn, "toy-1") == row
    assert db.resolve_run(conn, "toy-1") == row
    assert db.resolve_run(conn, "ff-11") == row
    assert db.resolve_run(conn, "FF-11") == row
    assert db.resolve_run(conn, "nope") is None


def test_an_id_wins_over_an_alias_of_another_run(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("first", 1.0))
    db.create_run(conn, make_run("second", 2.0, alias="first"))
    assert db.resolve_run(conn, "first").id == "first"


def test_a_taken_alias_is_refused_and_names_the_holder(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("one", 1.0, alias="ff-10"))
    with pytest.raises(db.AliasTakenError, match="alias ff-10 is taken by run one") as caught:
        db.create_run(conn, make_run("two", 2.0, alias="ff-10"))
    assert caught.value.run_id == "one"
    assert db.get_run(conn, "two") is None


def test_runs_without_an_alias_do_not_clash(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("one", 1.0))
    db.create_run(conn, make_run("two", 2.0))
    assert [r.alias for r in db.list_runs(conn)] == [None, None]


def test_a_duplicate_id_is_not_reported_as_a_taken_alias(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("one", 1.0, alias="a"))
    with pytest.raises(sqlite3.IntegrityError):
        db.create_run(conn, make_run("one", 2.0, alias="b"))


def test_deleting_a_run_frees_its_alias(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("one", 1.0, alias="ff-10"))
    db.delete_run(conn, "one")
    db.create_run(conn, make_run("two", 2.0, alias="ff-10"))
    assert db.resolve_run(conn, "ff-10").id == "two"


def test_an_older_database_without_the_column_is_upgraded(tmp_path):
    path = tmp_path / "factory.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE runs (id TEXT PRIMARY KEY, flow TEXT NOT NULL, flow_dir TEXT NOT NULL, "
        "flow_hash TEXT NOT NULL, args_json TEXT NOT NULL, status TEXT NOT NULL, pid INTEGER, "
        "heartbeat_at REAL, created_at REAL NOT NULL, updated_at REAL NOT NULL, error TEXT)"
    )
    old.execute(
        "INSERT INTO runs VALUES "
        "('old', 'toy', '/f', 'h', '{}', 'done', NULL, NULL, 1.0, 1.0, NULL)"
    )
    old.commit()
    old.close()
    conn = db.open_db(path)
    assert db.get_run(conn, "old").alias is None
    db.create_run(conn, make_run("new", 2.0, alias="ff-1"))
    with pytest.raises(db.AliasTakenError):
        db.create_run(conn, make_run("newer", 3.0, alias="ff-1"))
    db.create_run(conn, make_run("other", 4.0))


def test_open_db_adds_task_id_to_older_steps_and_calls_tables(tmp_path):
    path = tmp_path / "factory.db"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE steps (run_id TEXT NOT NULL, seq INTEGER NOT NULL, node TEXT NOT NULL, "
        "started_at REAL NOT NULL, ended_at REAL, status TEXT NOT NULL, "
        "PRIMARY KEY (run_id, seq));"
        "INSERT INTO steps VALUES ('r', 1, 'n', 1.0, 2.0, 'done');"
        "CREATE TABLE calls (run_id TEXT NOT NULL, seq INTEGER NOT NULL, node TEXT NOT NULL, "
        "round INTEGER, role TEXT NOT NULL, session_id TEXT NOT NULL, resumed INTEGER NOT NULL, "
        "pid INTEGER, started_at REAL NOT NULL, ended_at REAL, status TEXT NOT NULL, "
        "exit_code INTEGER, cost_usd REAL, num_turns INTEGER, permission_denials TEXT, "
        "error TEXT, PRIMARY KEY (run_id, seq));"
        "INSERT INTO calls (run_id, seq, node, role, session_id, resumed, started_at, status) "
        "VALUES ('r', 1, 'n', 'role', 's', 0, 1.0, 'done');"
    )
    old.close()
    conn = db.open_db(path)
    assert [s.task_id for s in db.list_steps(conn, "r")] == [None]
    assert db.get_call(conn, "r", 1).task_id is None
    db.step_started(conn, "r", "m", "task-1")
    db.call_started(conn, "r", "m", None, "role", "s", resumed=False, task_id="task-1")
    assert db.list_steps(conn, "r")[-1].task_id == "task-1"
    assert db.get_call(conn, "r", 2).task_id == "task-1"


def test_commands_are_recorded_listed_closed_and_deleted_with_the_run(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    db.create_run(conn, make_run("other", 1.0))
    first = db.command_started(conn, "r", "verify", "t1", ["sh", "-c", "x y"], "/w")
    second = db.command_started(conn, "r", "left", None, ["ls"], "/w")
    assert db.command_started(conn, "other", "n", None, ["ls"], "/w") == 1
    assert (first, second) == (1, 2)
    db.command_log_path(conn, "r", first, "commands/001-verify.log")
    db.command_ended(conn, "r", first, "done", 2)
    rows = db.list_commands(conn, "r")
    assert [(c.seq, c.node, c.task_id, c.status, c.exit_code) for c in rows] == [
        (1, "verify", "t1", "done", 2),
        (2, "left", None, "running", None),
    ]
    assert rows[0].argv == ["sh", "-c", "x y"] and rows[0].log == "commands/001-verify.log"
    assert [c.seq for c in db.list_commands(conn, "r", task_id="t1")] == [1]
    db.close_open_commands(conn, "r")
    closed = db.list_commands(conn, "r")[1]
    assert closed.status == "interrupted" and closed.ended_at is not None
    assert db.list_commands(conn, "r")[0].status == "done"
    db.delete_run(conn, "r")
    assert db.list_commands(conn, "r") == []
    assert len(db.list_commands(conn, "other")) == 1


def test_list_all_steps_and_calls_cover_every_run_in_run_and_seq_order(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("b", 1.0))
    db.create_run(conn, make_run("a", 2.0))
    db.step_started(conn, "b", "start")
    db.step_started(conn, "a", "start")
    db.step_started(conn, "b", "step", task_id="t1")
    db.call_started(conn, "b", "step", None, "worker", "s1", False)
    db.call_started(conn, "a", "start", 1, "worker", "s2", False)
    db.call_started(conn, "b", "step", None, "worker", "s3", True)
    assert [(s.run_id, s.seq, s.node, s.task_id) for s in db.list_all_steps(conn)] == [
        ("a", 1, "start", None),
        ("b", 1, "start", None),
        ("b", 2, "step", "t1"),
    ]
    assert [(c.run_id, c.seq, c.session_id) for c in db.list_all_calls(conn)] == [
        ("a", 1, "s2"),
        ("b", 1, "s1"),
        ("b", 2, "s3"),
    ]


def test_a_sleep_request_is_set_on_a_running_run_and_cleared_by_a_status_or_a_claim(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    assert not db.sleep_requested(conn, "r")
    assert db.request_sleep(conn, "r")
    assert db.sleep_requested(conn, "r")
    db.set_status(conn, "r", "asleep")
    assert not db.sleep_requested(conn, "r")
    assert not db.request_sleep(conn, "r"), "only a running run takes a request"
    assert db.claim_run(conn, "r", pid=7, expected_status="asleep", expected_pid=None)
    assert db.request_sleep(conn, "r")
    db.set_status(conn, "r", "running")
    assert db.claim_run(conn, "r", pid=8, expected_status="running", expected_pid=7)
    assert not db.sleep_requested(conn, "r")


def test_a_call_records_its_cwd_and_workspace(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    seq = db.call_started(
        conn, "r", "n", 1, "role", "s", resumed=False, cwd="/w/sub", workspace="/w"
    )
    call = db.get_call(conn, "r", seq)
    assert (call.cwd, call.workspace) == ("/w/sub", "/w")


def test_ending_a_call_or_command_leaves_one_already_closed_as_it_is(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("r", 1.0))
    call = db.call_started(conn, "r", "n", 1, "role", "s", resumed=False)
    command = db.command_started(conn, "r", "n", None, ["true"], "/w")
    db.close_open_calls(conn, "r")
    db.close_open_commands(conn, "r")
    db.call_ended(conn, "r", call, "failed", -9, None, None, None, None, "killed")
    db.command_ended(conn, "r", command, "done", -9)
    assert db.get_call(conn, "r", call).status == "interrupted"
    assert db.list_commands(conn, "r")[0].status == "interrupted"


# The first shape factory.db ever had (before any column or table was added).
OLDEST_SCHEMA = """
CREATE TABLE runs (id TEXT PRIMARY KEY, flow TEXT NOT NULL, flow_dir TEXT NOT NULL,
    flow_hash TEXT NOT NULL, args_json TEXT NOT NULL, status TEXT NOT NULL, pid INTEGER,
    heartbeat_at REAL, created_at REAL NOT NULL, updated_at REAL NOT NULL, error TEXT);
CREATE TABLE steps (run_id TEXT NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL,
    node TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL, status TEXT NOT NULL,
    PRIMARY KEY (run_id, seq));
INSERT INTO runs VALUES ('old', 'toy', '/f', 'h', '{}', 'done', NULL, NULL, 1.0, 1.0, NULL);
INSERT INTO steps VALUES ('old', 1, 'start', 1.0, 2.0, 'done');
"""


def columns(conn: sqlite3.Connection) -> dict[str, set[str]]:
    tables = [
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    ]
    return {t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")} for t in tables}


def oldest_db(path: Path) -> None:
    old = sqlite3.connect(path)
    old.executescript(OLDEST_SCHEMA)
    old.close()


def test_the_oldest_database_is_migrated_to_the_current_schema_and_version(tmp_path):
    oldest_db(tmp_path / "old.db")
    with db.connect(tmp_path / "old.db") as migrated, db.connect(tmp_path / "new.db") as fresh:
        assert columns(migrated) == columns(fresh)
        for conn in (migrated, fresh):
            assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert db.get_run(migrated, "old").status == "done"
        assert [s.node for s in db.list_steps(migrated, "old")] == ["start"]


def test_a_database_from_a_newer_floop_is_refused(tmp_path):
    path = tmp_path / "factory.db"
    with db.connect(path) as conn:
        conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    with pytest.raises(db.SchemaTooNewError):
        db.open_db(path)


def test_connect_closes_the_connection(tmp_path):
    with db.connect(tmp_path / "factory.db") as conn:
        db.create_run(conn, make_run("r", 1.0))
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


# Opens the database given as argv[1] at the time given as argv[2].
OPEN_AT_ONCE = """
import sys, time
from pathlib import Path
from floop import db
time.sleep(max(0.0, float(sys.argv[2]) - time.time()))
with db.connect(Path(sys.argv[1])) as conn:
    db.list_runs(conn)
"""


@pytest.mark.parametrize("shape", ["oldest", "none"])
def test_processes_opening_an_old_or_missing_database_at_once_all_succeed(tmp_path, shape):
    path = tmp_path / "factory.db"
    if shape == "oldest":
        oldest_db(path)
    start = time.time() + 1.5
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", OPEN_AT_ONCE, str(path), str(start)],
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(8)
    ]
    results = [p.communicate(timeout=60)[1] for p in procs]
    assert [p.returncode for p in procs] == [0] * len(procs), results
    assert results == [""] * len(procs)
    with db.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_set_flow_hash_changes_only_the_hash(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    row = make_run("toy-1", 100.0)
    db.create_run(conn, row)
    db.set_flow_hash(conn, "toy-1", "def")
    assert db.get_run(conn, "toy-1") == db.RunRow(**{**row.__dict__, "flow_hash": "def"})
