# ABOUTME: Pure text and calls of floop-dev's GitHub end: `gh issue view` into a page, the
# ABOUTME: description input, `gh pr list`/`gh pr create` as a draft, and the PR body.
import json
from pathlib import Path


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


def pr_body(summary: str, issue: int) -> str:
    return f"{summary.strip()}\n\nCloses #{issue}\n"
