# ABOUTME: What each node execution wrote to the flow state, read from LangGraph's checkpoint
# ABOUTME: history by task id, without importing the flow; plus the task-id and rounds helpers.
import sqlite3
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from floop.db import StepRow


def task_id_from_namespace(namespace: str | None) -> str | None:
    """The task id in a `langgraph_checkpoint_ns` (`<node>:<task id>`; nested graphs join their
    levels with `|`): what follows the last `:` of the last level. None when there is none."""
    if not namespace:
        return None
    last_level = namespace.split("|")[-1]
    if ":" not in last_level:
        return None
    return last_level.rsplit(":", 1)[1] or None


def is_state_channel(channel: str) -> bool:
    """LangGraph's own channels (`branch:*` triggers, `join:*`, and `__error__`, `__interrupt__`,
    `__pregel_tasks`, `__no_writes__`) are not flow state keys."""
    return not channel.startswith("__") and ":" not in channel


def state_writes(pending: list[tuple[str, str, Any]]) -> dict[str, dict[str, Any]]:
    """Group `(task_id, channel, value)` writes by task, keeping the state keys. A key written
    twice keeps the last value. Tasks that wrote only LangGraph's own channels have no entry."""
    result: dict[str, dict[str, Any]] = {}
    for task_id, channel, value in pending:
        if is_state_channel(channel):
            result.setdefault(task_id, {})[channel] = value
    return result


def node_writes(conn: sqlite3.Connection, run_id: str) -> dict[str, dict[str, Any]]:
    """task id -> the state keys that node execution wrote, from the run's checkpoints."""
    saver = SqliteSaver(conn)
    pending: list[tuple[str, str, Any]] = []
    for checkpoint in saver.list({"configurable": {"thread_id": run_id}}):
        pending.extend(checkpoint.pending_writes or [])
    return state_writes(pending)


def node_rounds(steps: list[StepRow]) -> dict[str, list[str]]:
    """node -> its executions' task ids in order of their first step row. Round N of a node is
    the Nth. Rows without a task id (runs from before they were recorded) count for nothing."""
    rounds: dict[str, list[str]] = {}
    for s in sorted(steps, key=lambda s: s.seq):
        if s.task_id is None:
            continue
        ids = rounds.setdefault(s.node, [])
        if s.task_id not in ids:
            ids.append(s.task_id)
    return rounds
