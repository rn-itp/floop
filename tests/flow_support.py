# ABOUTME: Imports modules of a flow in this repo (implement-review, floop-dev) for its tests, as
# ABOUTME: submodules of the flow's package (`floop_flows.<folder>`), loaded by load_flow.
import importlib
import sys
import types

from floop.config import Config
from floop.discovery import FLOWS_PACKAGE, FlowSpec, load_flow
from floop.discovery import find_flow as locate_flow

from .conftest import DEV, EXAMPLES

FOLDERS = {"implement_review": EXAMPLES / "implement_review", "floop_dev": DEV / "floop_dev"}


def flow_module(name: str, flow: str = "implement_review") -> types.ModuleType:
    package = f"{FLOWS_PACKAGE}.{flow}"
    if package not in sys.modules:
        load_flow(flow.replace("_", "-"), FOLDERS[flow])
    return importlib.import_module(f"{package}.{name}")


def find_flow(config: Config, name: str) -> FlowSpec:
    """Find and import a general flow of the config's floop home (no trust check)."""
    found = locate_flow(config, name, config.home)
    return load_flow(found.name, found.dir)
