#!/usr/bin/env bash
# ABOUTME: Spikes 16-17: kill -9 in the middle of a node, then resume from SqliteSaver in a new process;
# ABOUTME: then answer the interrupt() gate from yet another process with Command(resume=...).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
W="$(mktemp -d)"; export SPIKE_LOG="$W/log"; DB="$W/cp.sqlite"
echo "== 16: start with a slow implement in round 2, kill -9 while it runs"
SLOW_IMPLEMENT=30 "$HERE/run_lg.sh" "$HERE/lg_driver.py" "$DB" t1 start & PID=$!
until grep -q "implement start r2" "$SPIKE_LOG" 2>/dev/null; do sleep 0.2; done
# kill the python process itself (its pid is in the log): killing the `uv run` wrapper leaves the child alive
PYPID=$(grep "implement start r2" "$SPIKE_LOG" | cut -d" " -f1)
kill -9 "$PYPID"; wait $PID 2>/dev/null; echo "killed python pid $PYPID (wrapper rc=$?)"
sleep 1; ps -p "$PYPID" >/dev/null && echo "STILL ALIVE (bad)" || echo "python process gone"
"$HERE/run_lg.sh" "$HERE/lg_driver.py" "$DB" t1 state
echo "== 16: resume in a new process (no SLOW)"
"$HERE/run_lg.sh" "$HERE/lg_driver.py" "$DB" t1 resume
echo "== 17: answer the gate from a third process: reject, then approve"
"$HERE/run_lg.sh" "$HERE/lg_driver.py" "$DB" t1 respond '{"decision":"reject","note":"more tests"}'
"$HERE/run_lg.sh" "$HERE/lg_driver.py" "$DB" t1 respond '{"decision":"approve"}'
echo "== log (pid, event)"; cat "$SPIKE_LOG"
