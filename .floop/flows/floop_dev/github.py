# ABOUTME: Pure text and calls of floop-dev's GitHub end: `gh issue view` into a page, the
# ABOUTME: description input, `gh pr list`/`gh pr create` as a draft, and the PR body.
import json
from pathlib import Path
from typing import Any

from .ledger import count
from .routes import outcome

UNRESOLVED = ("disputed", "open", "rejected")


def issue_view_argv(number: int) -> list[str]:
    return ["gh", "issue", "view", str(number), "--json", "number,title,url,body,comments"]


def issue_title(view: str) -> str:
    return json.loads(view)["title"]


def issue_markdown(view: str) -> str:
    """The issue as the agents read it: title, link, body, then each comment."""
    issue = json.loads(view)
    lines = [f"# #{issue['number']}: {issue['title']}", "", issue["url"], ""]
    lines.append(issue["body"].strip() or "(no description)")
    if issue["comments"]:
        lines += ["", "## Comments"]
        for comment in issue["comments"]:
            author = comment["author"]["login"]
            lines += ["", f"### {author}, {comment['createdAt']}", "", comment["body"].strip()]
    return "\n".join(lines) + "\n"


def description_text(value: str) -> str:
    """`--description`: free text, or `@file` to read it from a file."""
    if value.startswith("@"):
        return Path(value[1:]).expanduser().read_text()
    return value


def list_argv(branch: str) -> list[str]:
    return ["gh", "pr", "list", "--head", branch, "--state", "open", "--json", "url"]


def existing_pr_url(listing: str) -> str | None:
    """The URL of the first PR in `gh pr list --json url` output; None when there is none."""
    items = json.loads(listing) if listing.strip() else []
    return items[0]["url"] if items else None


def create_argv(base: str, branch: str, title: str) -> list[str]:
    """`gh pr create`: a draft against `base`, the body read from stdin."""
    return [
        "gh", "pr", "create", "--draft",
        "--base", base,
        "--head", branch,
        "--title", title,
        "--body-file", "-",
    ]  # fmt: skip


def pr_data(state: dict[str, Any]) -> str:
    """The facts of the run as Markdown: the input of the agent that writes the PR description."""
    plan = state["plan"]
    passed = state.get("test_passed")
    tests = "not run" if passed is None else "passed" if passed else "FAILED"
    ledger = state["ledger"]
    lines = [f"# {plan['title']}", "", "## Plan summary", "", plan["summary"].strip()]
    if plan.get("assumptions"):
        lines += ["", "Plan assumptions:", *[f"- {a}" for a in plan["assumptions"]]]
    lines += ["", "## What changed", "", (state.get("summary") or "(none)").strip()]
    lines += [
        "", "## Review outcome", "",
        f"- Outcome: {outcome(state)}",
        f"- Rounds: {state['round']}",
        f"- Tests: {tests}",
    ]  # fmt: skip
    if state.get("blocked"):
        lines.append(f"- The implementer is blocked: {state['blocked']}")
    lines += ["", "## Findings by status", ""]
    for status in ("fixed", "accepted", "rejected", "disputed", "open"):
        lines.append(f"- {status}: {count(ledger, status)}")
    unresolved = [f for f in ledger if f["status"] in UNRESOLVED]
    if unresolved:
        lines += ["", "## Unresolved findings", ""]
        for f in unresolved:
            lines.append(f"- {f['id']} [{f['status']}, {f['severity']}] {f['text']}")
            if f.get("argument"):
                lines.append(f"  - implementer: {f['argument']}")
            if f.get("reason"):
                lines.append(f"  - reviewer: {f['reason']}")
    listed = [a for a in state.get("assumptions", []) if a["items"]]
    if listed:
        lines += ["", "## Assumptions", ""]
        for entry in listed:
            lines += [f"- {entry['agent']}, round {entry['round']}: {i}" for i in entry["items"]]
    if state.get("diff_stat"):
        lines += ["", "## Diff stat", "", "```", state["diff_stat"].rstrip(), "```"]
    return "\n".join(lines) + "\n"


def pr_body(description: str, issue: int) -> str:
    """The agent's description, then `Closes #N` as the last line: the code owns the link."""
    closes = f"Closes #{issue}"
    text = description.strip()
    lines = [line for line in text.splitlines() if line.strip() != closes]
    text = "\n".join(lines).strip()
    return f"{text}\n\n{closes}\n" if text else f"{closes}\n"


def comment_argv(issue: int) -> list[str]:
    """`gh issue comment`: the text is read from stdin."""
    return ["gh", "issue", "comment", str(issue), "--body-file", "-"]


def comment_text(pr_url: str) -> str:
    return f"A draft pull request is open: {pr_url}\n"


def already_commented(view: str, pr_url: str) -> bool:
    """True when a comment of the issue (from `issue_view_argv`) already holds the PR URL."""
    return any(pr_url in c["body"] for c in json.loads(view)["comments"])
