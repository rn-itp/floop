# ABOUTME: Imports modules of the implement-review flow for its tests, as submodules of the
# ABOUTME: flow's package (`floop_flows.implement_review`), loaded by the factory's load_flow.
import importlib
import sys
import types

from floop.discovery import FLOWS_PACKAGE, load_flow

from .conftest import REPO

FOLDER = REPO / "flows" / "implement_review"
PACKAGE = f"{FLOWS_PACKAGE}.{FOLDER.name}"


def flow_module(name: str) -> types.ModuleType:
    if PACKAGE not in sys.modules:
        load_flow("implement-review", FOLDER)
    return importlib.import_module(f"{PACKAGE}.{name}")
