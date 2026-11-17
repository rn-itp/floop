#!/usr/bin/env bash
# ABOUTME: Spikes 3-5: does --resume keep the session id; does headless "/compact" work and which id
# ABOUTME: comes back; where token usage / context size live. Also tests --session-id pre-assignment.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$HERE/../tmp/spike-out}"; mkdir -p "$OUT"
cd "${DEMO:-$HOME/scratch/floop-demo}"
summ() { python3 - "$1" <<'PY'
import json, sys
for l in open(sys.argv[1]):
    e = json.loads(l)
    if e["type"] == "system" and e.get("subtype") not in ("hook_started", "hook_response", "thinking_tokens"):
        print("  system", e.get("subtype"), e.get("session_id"), {k: e[k] for k in e if k in ("compact_metadata", "status")})
    if e["type"] == "result":
        u = e["usage"]
        ctx = u["input_tokens"] + u["cache_read_input_tokens"] + u["cache_creation_input_tokens"]
        mu = next(iter(e["modelUsage"].values()))
        print(f"  result session={e['session_id']} turns={e['num_turns']} result={e['result'][:60]!r}")
        print(f"         usage in={u['input_tokens']} cache_read={u['cache_read_input_tokens']} cache_create={u['cache_creation_input_tokens']} out={u['output_tokens']} -> ctx~{ctx} / window={mu['contextWindow']}")
PY
}
SID=$(python3 -c 'import uuid;print(uuid.uuid4())')
echo "== new session with pre-assigned --session-id $SID"
claude -p "Remember the code word: PELICAN. Reply only: ok" --model haiku --session-id "$SID" \
  --output-format stream-json --verbose </dev/null > "$OUT/03a.jsonl"; summ "$OUT/03a.jsonl"

echo "== resume it"
claude -p "What was the code word? Reply only the word." --model haiku --resume "$SID" \
  --output-format stream-json --verbose </dev/null > "$OUT/03b.jsonl"; summ "$OUT/03b.jsonl"

echo "== resume with --session-id of an existing session (no --resume): what happens?"
claude -p "What was the code word?" --model haiku --session-id "$SID" \
  --output-format stream-json --verbose </dev/null > "$OUT/03c.jsonl" 2>&1 || echo "  exit=$?"; head -c 300 "$OUT/03c.jsonl"; echo

echo "== headless /compact"
claude -p "/compact" --model haiku --resume "$SID" --output-format stream-json --verbose </dev/null > "$OUT/04a.jsonl"; summ "$OUT/04a.jsonl"

echo "== after compact: resume original id again"
claude -p "What was the code word? Reply only the word." --model haiku --resume "$SID" \
  --output-format stream-json --verbose </dev/null > "$OUT/04b.jsonl"; summ "$OUT/04b.jsonl"
