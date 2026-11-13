# ABOUTME: Unit tests for the `flow-factory list` text: argument rows from a click command and
# ABOUTME: the formatting of flow listings, including flows that cannot load.
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, Field

from flow_factory.discovery import args_command
from flow_factory.listing import ArgRow, FlowListing, arg_rows, format_listing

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
        "a  Does a.\n"
        "    --project PATH  required   The repo\n"
        "    --n INTEGER     default 3  Rounds\n"
        "\n"
        "b  (no description)"
    )


def test_format_without_args_and_with_error():
    listings = [
        FlowListing("a", "Does a.", (ArgRow("--n", "INTEGER", "default 3", "Rounds"),)),
        FlowListing("broken", "", error="boom"),
    ]
    assert format_listing(listings, with_args=False) == ("a  Does a.\n\nbroken  cannot load: boom")
