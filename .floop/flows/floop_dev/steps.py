# ABOUTME: Deterministic steps of floop-dev, all through an Executor: the worktree, the tests,
# ABOUTME: one commit per round, the diff against the base, the squash into one commit, cleanup.
from pathlib import Path

from floop.executor import Executor
from floop.git import run_git


class WorktreeError(Exception):
    """The project or the worktree folder is not what the flow expects."""


def _toplevel(ex: Executor, folder: Path) -> Path:
    return Path(run_git(ex, folder, "rev-parse", "--show-toplevel").stdout.strip()).resolve()


def create_worktree(ex: Executor, project: Path, worktree: Path, branch: str, base: str) -> str:
    """Create `branch` from `base` in a new worktree and return the base commit. Safe to rerun:
    an existing worktree is reused and its base is the merge base with `base`."""
    if _toplevel(ex, project) != project.resolve():
        raise WorktreeError(f"{project} is not the top level of a git repository")
    _exclude(ex, project, worktree)
    if worktree.exists():
        # A folder without its own .git would make git fall back to the main checkout.
        if _toplevel(ex, worktree) != worktree.resolve():
            raise WorktreeError(f"{worktree} exists but is not the worktree of this run")
        current = run_git(ex, worktree, "branch", "--show-current").stdout.strip()
        if current != branch:
            raise WorktreeError(f"{worktree} is on branch {current!r}, expected {branch!r}")
        return run_git(ex, worktree, "merge-base", "HEAD", base).stdout.strip()
    base_sha = run_git(ex, project, "rev-parse", "--verify", f"{base}^{{commit}}").stdout.strip()
    run_git(ex, project, "worktree", "add", "-q", "-b", branch, str(worktree), base_sha)
    return base_sha


def _exclude(ex: Executor, project: Path, worktree: Path) -> None:
    """Keep the worktree folder out of the main checkout's `git status`."""
    rel = worktree.relative_to(project).parts[0]
    if run_git(ex, project, "check-ignore", "-q", f"{rel}/", check=False).returncode == 0:
        return
    exclude = run_git(ex, project, "rev-parse", "--git-path", "info/exclude").stdout.strip()
    # The append runs in the executor: `.git/info` is writable by agents, and in a sandbox a
    # planted link can only lead to a file the sandbox sees, never to a host file.
    done = ex.run(["sh", "-c", _APPEND_EXCLUDE, "sh", exclude, rel], cwd=project)
    if done.returncode != 0:
        raise WorktreeError(f"cannot add /{rel}/ to {exclude}: {done.stderr.strip()}")


_APPEND_EXCLUDE = """
test ! -L "$1" || { echo "$1 is a symbolic link" >&2; exit 1; }
mkdir -p "$(dirname "$1")" && printf '\\n/%s/\\n' "$2" >> "$1"
"""


def run_tests(
    ex: Executor, worktree: Path, command: str, timeout_s: float | None = None
) -> tuple[bool, str]:
    """Run the test command; ExecutorTimeout (the step fails) when it outlives `timeout_s`."""
    done = ex.run(["sh", "-c", f"exec 2>&1\n{command}"], cwd=worktree, timeout=timeout_s)
    output = f"$ {command}\n{done.stdout}\nexit code: {done.returncode}\n"
    return done.returncode == 0, output


def test_excerpt(output: str, limit: int) -> str:
    """The whole output when it fits in `limit` characters; else its start (a quarter) and its end
    (the rest) around a line saying how much was left out."""
    if len(output) <= limit:
        return output
    head = limit // 4
    tail = limit - head
    left_out = len(output) - head - tail
    return f"{output[:head]}\n[… {left_out} characters left out …]\n{output[-tail:]}"


def commit_round(ex: Executor, worktree: Path, message: str, base_sha: str) -> str | None:
    """Commit everything as `message`; None when nothing changed. A rerun finds the commit."""
    log = run_git(ex, worktree, "log", "--format=%H %s", f"{base_sha}..HEAD").stdout
    for line in log.splitlines():
        sha, _, subject = line.partition(" ")
        if subject == message:
            return sha
    run_git(ex, worktree, "add", "-A")
    if run_git(ex, worktree, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return None
    run_git(ex, worktree, "commit", "-q", "-m", message)
    return run_git(ex, worktree, "rev-parse", "HEAD").stdout.strip()


def diff_since(ex: Executor, worktree: Path, base_sha: str) -> tuple[str, str]:
    # No external diff drivers or textconv filters from repo config: they would run code.
    plain = ("diff", "--no-ext-diff", "--no-textconv")
    stat = run_git(ex, worktree, *plain, "--stat", base_sha, "HEAD").stdout
    patch = run_git(ex, worktree, *plain, base_sha, "HEAD").stdout
    return stat, patch


def current_base(ex: Executor, worktree: Path, onto: str, fallback: str) -> str:
    """Where the branch meets `onto` now (a merge of a newer base moves it); `fallback` when
    `onto` is missing or shares no history with HEAD."""
    done = run_git(ex, worktree, "merge-base", "HEAD", onto, check=False)
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else fallback


def squash_onto(
    ex: Executor, worktree: Path, onto: str, message: str
) -> tuple[str | None, list[str]]:
    """Turn the branch into one commit with `message` on top of `onto`. Returns (sha, []), or
    (None, files) when the change conflicts with `onto`: then nothing is touched. Safe to rerun:
    a branch that already is that one commit on `onto` is kept."""
    subject = message.splitlines()[0]
    onto_sha = run_git(ex, worktree, "rev-parse", "--verify", f"{onto}^{{commit}}").stdout.strip()
    log = run_git(ex, worktree, "log", "--format=%s", f"{onto_sha}..HEAD").stdout.splitlines()
    parent = run_git(ex, worktree, "rev-parse", "--verify", "-q", "HEAD^", check=False)
    if log == [subject] and parent.stdout.strip() == onto_sha:
        return run_git(ex, worktree, "rev-parse", "HEAD").stdout.strip(), []
    merged = run_git(
        ex, worktree, "merge-tree", "--write-tree", "--name-only", onto_sha, "HEAD", check=False
    )
    if merged.returncode == 1:
        lines = merged.stdout.splitlines()[1:]
        return None, lines[: lines.index("")] if "" in lines else lines
    if merged.returncode != 0:
        raise WorktreeError(f"git merge-tree failed ({merged.returncode}): {merged.stderr.strip()}")
    tree = merged.stdout.splitlines()[0]
    if tree == run_git(ex, worktree, "rev-parse", f"{onto_sha}^{{tree}}").stdout.strip():
        raise WorktreeError(f"no changes against {onto}: nothing to open a pull request for")
    new = run_git(ex, worktree, "commit-tree", tree, "-p", onto_sha, "-m", message).stdout.strip()
    run_git(ex, worktree, "reset", "-q", "--keep", new)
    return new, []


def remove_worktree(ex: Executor, project: Path, worktree: Path) -> bool:
    """Remove the worktree, keep its branch. False (and nothing removed) if it has changes."""
    done = run_git(ex, project, "worktree", "remove", str(worktree), check=False)
    return done.returncode == 0
