#!/usr/bin/env bash
# ABOUTME: Spike 1: which stream-json event carries the session id, and how early.
# ABOUTME: Runs one tiny Haiku call and prints each event's type/subtype/session_id with a timestamp.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$HERE/../tmp/spike-out}"; mkdir -p "$OUT"
cd "${DEMO:-$HOME/scratch/floop-demo}"
start=$(python3 -c 'import time;print(time.time())')
claude -p "Reply with the single word: pong" --model haiku --output-format stream-json --verbose </dev/null \
  | tee "$OUT/01.jsonl" | python3 "$HERE/events.py" "$start"
