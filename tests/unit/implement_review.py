# ABOUTME: Imports modules of the implement-review flow for its unit tests, as submodules of the
# ABOUTME: flow's package (`floop_flows.implement_review`), the way the factory loads them.
import importlib
import sys
import types

from ..conftest import REPO

FOLDER = REPO / "flows" / "implement_review"
PACKAGE = "floop_flows.implement_review"


def flow_module(name: str) -> types.ModuleType:
    if "floop_flows" not in sys.modules:
        root = types.ModuleType("floop_flows")
        root.__path__ = []
        sys.modules["floop_flows"] = root
    if PACKAGE not in sys.modules:
        package = types.ModuleType(PACKAGE)
        package.__path__ = [str(FOLDER)]
        sys.modules[PACKAGE] = package
    return importlib.import_module(f"{PACKAGE}.{name}")
