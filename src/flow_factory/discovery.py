# ABOUTME: Finds flows in the configured flow_paths, imports their flow.py, and turns a flow's
# ABOUTME: pydantic Args model into a click command so flow arguments become CLI options.
from __future__ import annotations

import importlib.util
import sys
import typing
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal

import click
from pydantic import BaseModel, ValidationError

from flow_factory.config import Config

if TYPE_CHECKING:
    from langgraph.graph import StateGraph

    from flow_factory.context import FlowContext


class FlowError(Exception):
    """A flow cannot be found, loaded or used."""


@dataclass(frozen=True)
class FlowSpec:
    name: str
    dir: Path
    module: ModuleType
    args_model: type[BaseModel]
    build: Callable[[FlowContext], StateGraph]


def flow_name(folder: Path) -> str:
    return folder.name.replace("_", "-")


def discover_flows(config: Config) -> dict[str, FlowSpec]:
    found: dict[str, Path] = {}
    for root in config.flow_paths:
        for folder in sorted(p for p in root.iterdir() if (p / "flow.py").is_file()):
            name = flow_name(folder)
            if name in found:
                raise FlowError(f"flow {name!r} is defined twice: {found[name]} and {folder}")
            found[name] = folder
    return {name: load_flow(name, folder) for name, folder in found.items()}


def find_flow(config: Config, name: str) -> FlowSpec:
    flows = discover_flows(config)
    if name not in flows:
        known = ", ".join(sorted(flows)) or "none"
        raise FlowError(f"unknown flow {name!r} (known flows: {known})")
    return flows[name]


def load_flow(name: str, folder: Path) -> FlowSpec:
    source = folder / "flow.py"
    module_name = f"flow_factory_flows.{folder.name}"
    spec = importlib.util.spec_from_file_location(module_name, source)
    if spec is None or spec.loader is None:
        raise FlowError(f"cannot import {source}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    sys.path.insert(0, str(folder))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(folder))
    args_model = getattr(module, "Args", None)
    build = getattr(module, "build", None)
    if not (isinstance(args_model, type) and issubclass(args_model, BaseModel)):
        raise FlowError(f"{source} must define `class Args(BaseModel)`")
    if not callable(build):
        raise FlowError(f"{source} must define `build(ctx)`")
    return FlowSpec(name=name, dir=folder, module=module, args_model=args_model, build=build)


_CLICK_TYPES: dict[Any, click.ParamType] = {
    str: click.STRING,
    int: click.INT,
    float: click.FLOAT,
    Path: click.Path(path_type=Path),
}


def args_command(model: type[BaseModel], callback: Callable[[BaseModel], None]) -> click.Command:
    params: list[click.Parameter] = []
    for field_name, field in model.model_fields.items():
        option = "--" + field_name.replace("_", "-")
        required = field.is_required()
        default = None if required else field.default
        annotation = field.annotation
        if annotation is bool:
            negative = "--no-" + field_name.replace("_", "-")
            params.append(
                click.Option(
                    [f"{option}/{negative}", field_name],
                    default=default,
                    required=required,
                    help=field.description,
                    show_default=not required,
                )
            )
            continue
        if typing.get_origin(annotation) is Literal:
            param_type: click.ParamType = click.Choice(
                [str(v) for v in typing.get_args(annotation)]
            )
        elif annotation in _CLICK_TYPES:
            param_type = _CLICK_TYPES[annotation]
        else:
            raise FlowError(
                f"{model.__name__}.{field_name}: unsupported argument type {annotation!r} "
                "(use str, int, float, bool, Path or Literal)"
            )
        params.append(
            click.Option(
                [option, field_name],
                type=param_type,
                default=default,
                required=required,
                help=field.description,
                show_default=not required,
            )
        )

    def invoke(**values: Any) -> None:
        try:
            args = model.model_validate(values)
        except ValidationError as exc:
            raise click.UsageError(str(exc)) from exc
        callback(args)

    return click.Command(name=None, params=params, callback=invoke, help=model.__doc__)
