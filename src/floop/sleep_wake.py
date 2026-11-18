# ABOUTME: The pure parts of `floop sleep` and `floop wake`: which runs each takes and the lines
# ABOUTME: they print. The stopping itself is the run's own process (engine), on a request.
from floop.db import RunRow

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
        f"resume it with: floop resume {ref(run)} --force"
    )
