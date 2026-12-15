# ABOUTME: Unit tests for the `floop list` text: argument rows from a click command and
# ABOUTME: the formatting of flow listings, including flows that cannot load.
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, Field

from floop.discovery import args_command
from floop.listing import ArgRow, FlowListing, arg_rows, format_listing

pytestmark = pytest.mark.unit


class Sample(BaseModel):
    project: Path = Field(description="The repository")
    max_rounds: int = Field(3, description="Review rounds")
    mode: Literal["fast", "slow"] = "fast"
    dry_run: bool = False


def test_arg_rows_come_from_the_click_command():
    rows = arg_rows(args_command(Sample, lambda a: None))
    assert rows == (
        ArgRow("--project", "PATH", "required", "The repository"),
        ArgRow("--max-rounds", "INTEGER", "default 3", "Review rounds"),
        ArgRow("--mode", "[fast|slow]", "default fast", ""),
        ArgRow("--dry-run", "BOOLEAN", "default False", ""),
    )


def test_format_aligns_columns_and_separates_flows():
    text = format_listing(
        [
            FlowListing(
                "a",
                "Does a.",
                (
                    ArgRow("--project", "PATH", "required", "The repo"),
                    ArgRow("--n", "INTEGER", "default 3", "Rounds"),
                ),
            ),
            FlowListing("b", "(no description)"),
        ]
    )
    assert text == (
        "a  general  Does a.\n"
        "    --project PATH  required   The repo\n"
        "    --n INTEGER     default 3  Rounds\n"
        "\n"
        "b  general  (no description)"
    )


def test_format_without_args_and_with_error():
    listings = [
        FlowListing("a", "Does a.", (ArgRow("--n", "INTEGER", "default 3", "Rounds"),)),
        FlowListing("broken", "", error="boom"),
    ]
    assert format_listing(listings, with_args=False) == (
        "a  general  Does a.\n\nbroken  general  cannot load: boom"
    )


def test_format_shows_the_project_place_and_marks_an_untrusted_project():
    listings = [
        FlowListing("mine", "Does it.", place="/work/p"),
        FlowListing("theirs", "", place="/work/q", trusted=False),
    ]
    assert format_listing(listings) == (
        "mine  /work/p  Does it.\n\ntheirs  /work/q  untrusted: floop trust /work/q"
    )
