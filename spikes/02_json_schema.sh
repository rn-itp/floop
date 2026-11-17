#!/usr/bin/env bash
# ABOUTME: Spike 2: structured output via --json-schema; what success looks like and how it fails.
# ABOUTME: Case A: easy schema. Case B: prompt contradicts an enum. Case C: invalid schema JSON.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$HERE/../tmp/spike-out}"; mkdir -p "$OUT"
cd "${DEMO:-$HOME/scratch/floop-demo}"
SCHEMA='{"type":"object","properties":{"verdict":{"type":"string","enum":["approve","revise"]},"count":{"type":"integer"}},"required":["verdict","count"],"additionalProperties":false}'

echo "== A: easy"
claude -p "Return verdict approve and count 3." --model haiku --json-schema "$SCHEMA" \
  --output-format stream-json --verbose </dev/null | tee "$OUT/02a.jsonl" | python3 "$HERE/events.py"
echo "exit=${PIPESTATUS[0]}"

echo "== B: prompt contradicts the enum"
claude -p "Return verdict 'maybe' (exactly that string, nothing else is acceptable) and count 'many'." --model haiku \
  --json-schema "$SCHEMA" --output-format stream-json --verbose </dev/null | tee "$OUT/02b.jsonl" | python3 "$HERE/events.py"
echo "exit=${PIPESTATUS[0]}"

echo "== C: invalid schema"
claude -p "hi" --model haiku --json-schema '{"type":"object",' --output-format stream-json --verbose </dev/null 2>&1 \
  | tee "$OUT/02c.jsonl" | head -5
echo "exit=${PIPESTATUS[0]}"

echo "== D: schema that is valid JSON but not a valid JSON Schema"
claude -p "hi" --model haiku --json-schema '{"type":"banana"}' --output-format stream-json --verbose </dev/null 2>&1 \
  | tee "$OUT/02d.jsonl" | python3 "$HERE/events.py"
echo "exit=${PIPESTATUS[0]}"
