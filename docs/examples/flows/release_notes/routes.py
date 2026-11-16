# ABOUTME: Routing for the release-notes flow: where to go after the human gate.
# ABOUTME: Pure functions over state, so they are unit tested without running the flow.
from langgraph.graph import END


def after_check(state: dict) -> str:
    return "draft" if state["decision"] == "revise" else END
