# ABOUTME: Describes the discovered flows (name, description, argument rows) and formats them as
# ABOUTME: plain text for `floop list`. Argument rows come from the click command of `run`.
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import click

from floop.config import Config
from floop.discovery import FlowError, FlowSpec, args_command, find_flows, load_flow
from floop.trust import is_trusted

NO_DESCRIPTION = "(no description)"
GENERAL = "general"


@dataclass(frozen=True)
class ArgRow:
    option: str
    type: str
    default: str  # "required" or "default <value>"
    description: str


@dataclass(frozen=True)
class FlowListing:
    name: str
    description: str
    args: tuple[ArgRow, ...] = ()
    error: str | None = None
    place: str = GENERAL
    """`general`, or the path of the project the flow belongs to."""
    trusted: bool = True
    """False: a project flow of an untrusted project, listed by name only (never imported)."""


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


def _type_label(param: click.Parameter) -> str:
    if isinstance(param.type, click.Choice):
        return "[" + "|".join(str(c) for c in param.type.choices) + "]"
    return param.type.name.upper()


def arg_rows(command: click.Command) -> tuple[ArgRow, ...]:
    rows = []
    for param in command.params:
        if not isinstance(param, click.Option):
            continue
        if param.required:
            default = "required"
        else:
            default = f"default {'-' if param.default is None else param.default}"
        rows.append(ArgRow(param.opts[0], _type_label(param), default, _one_line(param.help)))
    return tuple(rows)


def describe_flow(spec: FlowSpec) -> FlowListing:
    command = args_command(spec.args_model, lambda args: None)
    description = _one_line(spec.args_model.__doc__) or NO_DESCRIPTION
    return FlowListing(spec.name, description, arg_rows(command))


def list_flows(config: Config, start: Path) -> list[FlowListing]:
    """Every flow visible from `start`, sorted by name. A flow of an untrusted project is listed
    by name only and not imported. A flow that cannot be loaded is listed with its error
    instead of stopping the listing."""
    listings = []
    for name, found in sorted(find_flows(config, start).items()):
        place = GENERAL if found.project is None else str(found.project)
        if found.project is not None and not is_trusted(config, found.project):
            listings.append(FlowListing(name, "", place=place, trusted=False))
            continue
        try:
            listing = describe_flow(load_flow(name, found.dir))
            listings.append(replace(listing, place=place))
        except FlowError as exc:
            listings.append(FlowListing(name, "", error=_one_line(str(exc)), place=place))
    return listings


def format_listing(listings: list[FlowListing], with_args: bool = True) -> str:
    blocks = []
    for flow in listings:
        if flow.error is not None:
            blocks.append(f"{flow.name}  {flow.place}  cannot load: {flow.error}")
            continue
        if not flow.trusted:
            blocks.append(f"{flow.name}  {flow.place}  untrusted: floop trust {flow.place}")
            continue
        lines = [f"{flow.name}  {flow.place}  {flow.description}"]
        if with_args and flow.args:
            width_o = max(len(a.option) + len(a.type) + 1 for a in flow.args)
            width_d = max(len(a.default) for a in flow.args)
            for a in flow.args:
                head = f"{a.option} {a.type}".ljust(width_o)
                lines.append(f"    {head}  {a.default.ljust(width_d)}  {a.description}".rstrip())
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
