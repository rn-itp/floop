# ABOUTME: Spike helper for 16-17: start or resume the spike flow on a SqliteSaver thread, one process
# ABOUTME: per command, so crashes and cross-process resume are real. Usage: lg_driver.py DB THREAD start|resume|respond JSON|state
import json
import sqlite3
import sys

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from lg_common import build, log

db, thread, cmd = sys.argv[1], sys.argv[2], sys.argv[3]
conn = sqlite3.connect(db, check_same_thread=False)
graph = build().compile(checkpointer=SqliteSaver(conn))
config = {"configurable": {"thread_id": thread}}

if cmd == "start":
    out = graph.invoke({}, config)
elif cmd == "resume":
    out = graph.invoke(None, config)
elif cmd == "respond":
    out = graph.invoke(Command(resume=json.loads(sys.argv[4])), config)
if cmd != "state":
    log(f"invoke returned keys={sorted(out)} interrupt={[i.value for i in out.get('__interrupt__', [])]}")
snap = graph.get_state(config)
print(f"state: values={snap.values} next={snap.next} interrupts={[i.value for t in snap.tasks for i in t.interrupts]}")
