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


def test_pr_body_is_the_description_and_closes_the_issue_last():
    assert github.pr_body("  Why and what.\n\n", 7) == "Why and what.\n\nCloses #7\n"


def test_pr_body_does_not_double_closes():
    assert github.pr_body("Why.\n\nCloses #7", 7) == "Why.\n\nCloses #7\n"
    assert github.pr_body("Closes #7\n\nWhy.", 7).endswith("Why.\n\nCloses #7\n")


def finding(id_, status, **extra):
    return {
        "id": id_, "severity": "blocking", "text": f"text of {id_}", "status": status,
        "round": 1, "argument": "", "reason": "", **extra,
    }  # fmt: skip


def state(**extra):
    base = {
        "plan": {"title": "T", "summary": "Plan summary.", "assumptions": ["plan assumption"]},
        "summary": "Implementer summary.",
        "round": 2,
        "verdict": "approve",
        "blocked": None,
        "test_passed": True,
        "diff_stat": " a.py | 2 +-",
        "ledger": [],
        "assumptions": [
            {"agent": "implementer", "round": 1, "items": ["impl assumption"]},
            {"agent": "reviewer", "round": 1, "items": []},
        ],
    }
    return base | extra


def test_pr_data_for_a_clean_review():
    data = github.pr_data(state())
    for part in (
        "Plan summary.", "plan assumption", "Implementer summary.", "approved", "2",
        "passed", "a.py | 2 +-", "impl assumption",
    ):  # fmt: skip
        assert part in data
    assert "Unresolved" not in data


def test_pr_data_counts_all_and_details_only_unresolved():
    ledger = [
        finding("F1", "fixed"),
        finding("F2", "accepted"),
        finding("F3", "rejected", argument="not needed"),
        finding("F4", "disputed", argument="impl side", reason="reviewer side"),
        finding("F5", "open"),
    ]
    data = github.pr_data(state(ledger=ledger))
    assert "fixed: 1" in data and "disputed: 1" in data and "open: 1" in data
    assert "accepted: 1" in data and "rejected: 1" in data
    for part in ("F3", "not needed", "F4", "impl side", "reviewer side", "F5"):
        assert part in data
    assert "text of F1" not in data and "text of F2" not in data


def test_pr_data_for_blocked_and_round_limit_outcomes():
    assert "blocked" in github.pr_data(state(blocked="Which one?", verdict=None))
    assert "round limit reached" in github.pr_data(state(verdict="revise"))
    assert "FAILED" in github.pr_data(state(test_passed=False))


def test_comment_argv_text_and_already_commented():
    assert github.comment_argv(7) == ["gh", "issue", "comment", "7", "--body-file", "-"]
    url = "https://github.com/o/r/pull/9"
    assert url in github.comment_text(url)
    view = json.dumps(
        {**ISSUE, "comments": [{**ISSUE["comments"][0], "body": github.comment_text(url)}]}
    )
    assert github.already_commented(view, url)
    assert not github.already_commented(json.dumps(ISSUE), url)
