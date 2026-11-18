# ABOUTME: Stopping a run's processes when it goes to sleep: the child processes alive in this
# ABOUTME: process (commands, agents, in any thread) register a kill; stop_all kills them all.
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

_lock = threading.Lock()
_live: dict[int, Callable[[], None]] = {}
_stopping = threading.Event()


class RunStopping(KeyboardInterrupt):
    """The run is going to sleep and its processes were killed. A KeyboardInterrupt, so a
    flow's `except Exception` does not swallow it and Ctrl-C handling (kill, mark interrupted)
    applies as it is."""


@contextmanager
def tracked(kill: Callable[[], None]) -> Iterator[None]:
    """Register a live child process's kill for the duration of the block; refused with
    RunStopping once the run is stopping."""
    with _lock:
        check()
        key = id(kill)
        _live[key] = kill
    try:
        yield
    finally:
        with _lock:
            _live.pop(key, None)


def stop_all() -> None:
    """Refuse new processes and kill every registered one."""
    with _lock:
        _stopping.set()
        kills = list(_live.values())
    for kill in kills:
        kill()


def stopping() -> bool:
    return _stopping.is_set()


def check() -> None:
    if _stopping.is_set():
        raise RunStopping("the run is going to sleep")


def reset() -> None:
    """After the stop: the process may start processes again (a compaction)."""
    with _lock:
        _stopping.clear()
        _live.clear()
