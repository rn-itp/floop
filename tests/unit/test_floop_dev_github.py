# ABOUTME: Unit tests for floop-dev's GitHub text and calls: the issue page from `gh issue view`,
# ABOUTME: the description input, `gh pr create` as a draft, the PR body and finding an open PR.
import json

import pytest

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

github = flow_module("github", "floop_dev")

ISSUE = {
    "number": 23,
    "title": "The reviewer cannot search the code",
    "url": "https://github.com/o/r/issues/23",
    "body": "It has only Read.",
    "comments": [
        {"author": {"login": "someone"}, "createdAt": "2026-12-03T10:00:00Z", "body": "Agreed."}
    ],
}


def test_issue_view_asks_for_the_fields_the_page_needs():
    assert github.issue_view_argv(23) == [
        "gh", "issue", "view", "23", "--json", "number,title,url,body,comments",
    ]  # fmt: skip


def test_issue_page_has_title_url_body_and_comments():
    page = github.issue_markdown(json.dumps(ISSUE))
    assert page.startswith("# #23: The reviewer cannot search the code\n")
    assert "https://github.com/o/r/issues/23" in page
    assert "It has only Read." in page
    assert "## Comments" in page
    assert "### someone, 2026-12-03T10:00:00Z\n\nAgreed." in page


def test_issue_page_without_comments_or_body():
    page = github.issue_markdown(json.dumps({**ISSUE, "body": "", "comments": []}))
    assert "(no description)" in page
    assert "## Comments" not in page


def test_issue_title():
    assert github.issue_title(json.dumps(ISSUE)) == "The reviewer cannot search the code"


def test_description_is_text_or_a_file(tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("Start from the reviewer profile.\n")
    assert github.description_text("Plain words") == "Plain words"
    assert github.description_text(f"@{notes}") == "Start from the reviewer profile.\n"
    assert github.description_text("") == ""


def test_pr_create_is_a_draft_against_the_base_with_the_body_on_stdin():
    assert github.create_argv("dev", "floop/floop-7-x", "Fix the thing") == [
        "gh", "pr", "create", "--draft",
        "--base", "dev",
        "--head", "floop/floop-7-x",
        "--title", "Fix the thing",
        "--body-file", "-",
    ]  # fmt: skip


def test_pr_list_finds_the_branch_pr():
    assert github.list_argv("floop/floop-7-x") == [
        "gh", "pr", "list", "--head", "floop/floop-7-x", "--state", "open", "--json", "url",
    ]  # fmt: skip
    assert github.existing_pr_url('[{"url": "https://x/pull/1"}]') == "https://x/pull/1"
    assert github.existing_pr_url("[]") is None
    assert github.existing_pr_url("") is None


def test_pr_body_is_the_summary_and_closes_the_issue():
    assert github.pr_body("Why and what.\n", 7) == "Why and what.\n\nCloses #7\n"
