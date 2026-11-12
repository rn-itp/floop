# ABOUTME: Unit tests for turning a flow's pydantic Args model into a click command, so the
# ABOUTME: factory can offer flow arguments as CLI options without knowing what they mean.
from pathlib import Path
from typing import Literal

import click
import pytest
from pydantic import BaseModel, Field

from flow_factory.discovery import FlowError, args_command

pytestmark = pytest.mark.unit


class Sample(BaseModel):
    ticket: str = Field(description="The ticket key")
    count: int = 2
    ratio: float = 0.5
    dry_run: bool = False
    plan_file: Path = Path("plan.mdx")
    mode: Literal["fast", "slow"] = "fast"


def parse(model, argv):
    captured = []
    command = args_command(model, captured.append)
    command.main(argv, prog_name="run sample", standalone_mode=False)
    return captured[0]


def test_required_field_is_required_option():
    with pytest.raises(click.UsageError, match="ticket"):
        parse(Sample, [])


def test_defaults_and_types():
    args = parse(Sample, ["--ticket", "ABC-1", "--count", "3", "--ratio", "1.5"])
    assert args == Sample(ticket="ABC-1", count=3, ratio=1.5)


def test_bool_flag():
    assert parse(Sample, ["--ticket", "X", "--dry-run"]).dry_run is True
    assert parse(Sample, ["--ticket", "X", "--no-dry-run"]).dry_run is False


def test_path_option():
    assert parse(Sample, ["--ticket", "X", "--plan-file", "a/b.mdx"]).plan_file == Path("a/b.mdx")


def test_literal_is_choice():
    assert parse(Sample, ["--ticket", "X", "--mode", "slow"]).mode == "slow"
    with pytest.raises(click.BadParameter, match="fast"):
        parse(Sample, ["--ticket", "X", "--mode", "medium"])


def test_underscore_to_dash():
    with pytest.raises(click.NoSuchOption):
        parse(Sample, ["--ticket", "X", "--dry_run"])


def test_description_in_help():
    command = args_command(Sample, lambda args: None)
    help_text = command.get_help(click.Context(command, info_name="run sample"))
    assert "The ticket key" in help_text
    assert "--plan-file" in help_text


def test_unsupported_type_raises_flow_error():
    class Bad(BaseModel):
        tags: list[str] = []

    with pytest.raises(FlowError, match="tags"):
        args_command(Bad, lambda args: None)
