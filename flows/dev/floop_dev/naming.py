# ABOUTME: Names in a floop-dev run, all from the issue number: the key and alias (floop-<N>), the
# ABOUTME: branch, the round commits and the one squashed commit the PR holds.


def key(issue: int) -> str:
    return f"floop-{issue}"


def branch(key: str, run_id: str) -> str:
    """The run id's time and suffix keep a rerun after `floop delete` (the branch stays) apart."""
    return f"floop/{key}-{run_id.removeprefix('floop-dev-')}"


def round_commit(key: str, round_: int) -> str:
    return f"{key}: round {round_}"


def squash_message(key: str, title: str, summary: str) -> str:
    return f"{key}: {title}\n\n{summary.strip()}\n"
