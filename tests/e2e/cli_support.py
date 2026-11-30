# ABOUTME: Helpers shared by the e2e tests that drive the floop CLI: the run id and alias a command
# ABOUTME: prints, a run's status as `floop status` shows it, and the pid stored in its row.
from floop import db


def run_id_in(line: str) -> str:
    """The run id in a line `run <id> ...`, the first line floop prints for a run."""
    assert line.startswith("run "), line
    return line.split()[1]


def run_id_of(result) -> str:
    """The run id in the first line of a finished CLI call's output."""
    return run_id_in(result.stdout.splitlines()[0])


def alias_of(result) -> str:
    """The alias in the first line, `run <id> (<alias>)`."""
    first = result.stdout.splitlines()[0]
    assert first.endswith(")") and " (" in first
    return first.split(" (", 1)[1][:-1]


def status_of(ff, run_id) -> str:
    for line in ff("status").stdout.splitlines():
        parts = line.split()
        if parts and parts[1] == run_id:
            return parts[3]
    raise AssertionError(f"{run_id} not in status output")


def row_pid(ff_home, run_id):
    conn = db.open_db(ff_home / "factory.db")
    try:
        run = db.get_run(conn, run_id)
        return run.pid if run else None
    finally:
        conn.close()
