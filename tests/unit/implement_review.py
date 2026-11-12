# ABOUTME: Imports modules of the implement-review flow for its unit tests, as submodules of the
# ABOUTME: flow's package (`flow_factory_flows.implement_review`), the way the factory loads them.
import importlib
import sys
import types

from ..conftest import REPO

FOLDER = REPO / "flows" / "implement_review"
PACKAGE = "flow_factory_flows.implement_review"


def flow_module(name: str) -> types.ModuleType:
    if "flow_factory_flows" not in sys.modules:
        root = types.ModuleType("flow_factory_flows")
        root.__path__ = []
        sys.modules["flow_factory_flows"] = root
    if PACKAGE not in sys.modules:
        package = types.ModuleType(PACKAGE)
        package.__path__ = [str(FOLDER)]
        sys.modules[PACKAGE] = package
    return importlib.import_module(f"{PACKAGE}.{name}")
