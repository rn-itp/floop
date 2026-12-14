# ABOUTME: The rules of `floop sleep` / `floop wake` and the TUI's sleep screen: which runs each
# ABOUTME: takes, when a run has settled, the lines they print. The run's own process stops it.
from typing import Literal

from floop.db import RunRow
from floop.flow_hash import flow_hash

Kind = Literal["sleep", "wake"]

ALL_ASLEEP = "all runs asleep; safe to close the lid"
ALL_AWAKE = "all runs awake"


def ref(run: RunRow) -> str:
    """How a run is named to the user: its alias, else its id."""
    return run.alias or run.id


def to_sleep(runs: list[RunRow], shown: dict[str, str]) -> list[RunRow]:
    """The runs shown as running (`shown`: run id → displayed status); a dead run has no
    process to stop."""
    return [r for r in runs if shown.get(r.id) == "running"]


def to_wake(runs: list[RunRow]) -> list[RunRow]:
    """The asleep runs, the one that went to sleep first first."""
    return sorted((r for r in runs if r.status == "asleep"), key=lambda r: r.updated_at)


def stopped_line(run: RunRow, status: str) -> str:
    """`floop sleep`'s line once a run stopped; `status` is how it ended (asleep, or waiting,
    done, failed when it got there first, dead when its process died)."""
    if status == "dead":
        status = f"dead (its process is gone; continue it with: floop resume {ref(run)})"
    return f"{ref(run)}  {status}"


def skipped_line(run: RunRow) -> str:
    return (
        f"warning: skipped {ref(run)}: flow {run.flow} changed since the run started; "
        f"resume it with: floop resume {ref(run)} --accept-flow-change"
    )


def flow_changed(run: RunRow) -> bool:
    """The run's flow folder no longer has the hash it started with (reads the folder)."""
    return flow_hash(run.flow_dir) != run.flow_hash


def settled(kind: Kind, status: str, skipped: bool = False) -> bool:
    """A run is done with a sleep once it no longer runs, with a wake once it is no longer asleep
    (or was skipped)."""
    if kind == "sleep":
        return status != "running"
    return skipped or status != "asleep"


def screen_end(kind: Kind, skipped: list[str], one: str | None = None) -> str:
    """The TUI sleep screen's last line; `skipped` names the runs a wake left asleep; `one` is
    the ref of the only run a sleep put to sleep."""
    if kind == "sleep":
        if one is not None:
            return f"{one} is asleep: r wakes it"
        return "All runs asleep: safe to close the lid"
    if not skipped:
        return "All runs awake"
    return (
        f"Awake, except {', '.join(skipped)}: their flow changed "
        "(resume each with: floop resume <run> --accept-flow-change)"
    )
