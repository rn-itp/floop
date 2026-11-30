# ABOUTME: Helpers shared by the e2e tests of `floop tui`: build the app on a factory home, drive it
# ABOUTME: with Textual's headless pilot, wait, read a run's status, notifications, break the DB.
import asyncio
import sqlite3
import time

from floop import db
from floop.config import load_config
from floop.tui.app import FloopApp

SIZE = (130, 32)


def make_app(ff_home) -> FloopApp:
    return FloopApp(load_config(ff_home))


def drive(app: FloopApp, steps) -> None:
    """Run the app headless and hand the pilot to `steps` (an async function)."""

    async def main():
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await steps(pilot)

    asyncio.run(main())


async def wait_until(pilot, condition, timeout: float = 20, explain=None) -> None:
    """Wait for `condition`; on timeout `explain()` (if given) says what was seen instead."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        await pilot.pause(0.2)
    raise AssertionError(f"timed out: {explain() if explain else ''}")


def stored_status(ff_home, run_id) -> str | None:
    conn = db.open_db(ff_home / "factory.db")
    try:
        run = db.get_run(conn, run_id)
        return run.status if run else None
    finally:
        conn.close()


def notifications(app: FloopApp) -> list[str]:
    return [n.message for n in app._notifications]


def rename_table(ff_home, old: str, new: str) -> None:
    """A real database error for the TUI's reads: the table it reads is gone for a while."""
    conn = sqlite3.connect(ff_home / "factory.db", isolation_level=None)
    try:
        conn.execute(f"ALTER TABLE {old} RENAME TO {new}")
    finally:
        conn.close()
