# ABOUTME: Spike 15: is LangGraph's draw_ascii() (grandalf) readable on a graph with cycles?
# ABOUTME: Prints the ASCII and the Mermaid text for the spike flow.
from lg_common import build

g = build().compile().get_graph()
print(g.draw_ascii())
print(g.draw_mermaid())
