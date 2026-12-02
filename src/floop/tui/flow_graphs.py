# ABOUTME: The flow graphs the overview draws progress tracks from: each flow loaded once per
# ABOUTME: session, by name and folder; a flow that cannot load is remembered as None.
from pathlib import Path

from floop.db import RunRow
from floop.discovery import load_flow
from floop.overview import Graph
from floop.run_graph import flow_graph


class FlowGraphs:
    """`graphs(run)` is the graph of the run's flow (`run_graph.flow_graph`), or None when the
    flow cannot load (gone or broken). Each flow is loaded once, never every refresh."""

    def __init__(self) -> None:
        self.loaded: dict[tuple[str, Path], Graph | None] = {}

    def __call__(self, run: RunRow) -> Graph | None:
        key = (run.flow, run.flow_dir)
        if key not in self.loaded:
            try:
                self.loaded[key] = flow_graph(load_flow(run.flow, run.flow_dir))
            except Exception:  # as the run screen: any broken flow still shows its steps
                self.loaded[key] = None
        return self.loaded[key]
