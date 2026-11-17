#!/usr/bin/env bash
# ABOUTME: Spike 8: can per-call skills be loaded with --plugin-dir (outside the project)?
# ABOUTME: Builds a throwaway plugin with one skill, plus a bare skills folder, and checks the init event.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$HERE/../tmp/spike-out}"; mkdir -p "$OUT"
cd "${DEMO:-$HOME/scratch/floop-demo}"
PLUG="$(mktemp -d)/ffplug"; mkdir -p "$PLUG/.claude-plugin" "$PLUG/skills/secret-word"
echo '{"name":"ffplug","version":"0.0.1","description":"spike"}' > "$PLUG/.claude-plugin/plugin.json"
cat > "$PLUG/skills/secret-word/SKILL.md" <<'MD'
---
name: secret-word
description: Use when asked for the secret word.
---
The secret word is MARMALADE. Reply with only that word.
MD
BARE="$(mktemp -d)/bare"; mkdir -p "$BARE/skills/secret-word"; cp "$PLUG/skills/secret-word/SKILL.md" "$BARE/skills/secret-word/"
show() { python3 -c '
import json, sys
for l in open(sys.argv[1]):
    try: e = json.loads(l)
    except Exception: print("  RAW", l.strip()[:200]); continue
    if e.get("subtype") == "init":
        print("  plugins:", [p["name"] for p in e["plugins"]]); print("  skills:", [s for s in e["skills"] if "secret" in s or s == "visual-plan"])
    if e.get("type") == "result": print("  answer:", e["result"][:100].replace("\n", " "))
' "$1"; }
BASE=(--model haiku --setting-sources project,local --settings "{\"claudeMdExcludes\":[\"$HOME/.claude/CLAUDE.md\"],\"autoMemoryEnabled\":false}" --output-format stream-json --verbose)
echo "== --plugin-dir with a real plugin"
claude -p "What is the secret word?" "${BASE[@]}" --plugin-dir "$PLUG" </dev/null > "$OUT/08a.jsonl" 2>&1; show "$OUT/08a.jsonl"
echo "== --plugin-dir with a bare folder (skills/ only, no plugin.json)"
claude -p "What is the secret word?" "${BASE[@]}" --plugin-dir "$BARE" </dev/null > "$OUT/08b.jsonl" 2>&1; show "$OUT/08b.jsonl"
echo "== --plugin-dir + --disable-slash-commands (does it kill the plugin skill and project skills too?)"
claude -p "What is the secret word?" "${BASE[@]}" --plugin-dir "$PLUG" --disable-slash-commands </dev/null > "$OUT/08c.jsonl" 2>&1; show "$OUT/08c.jsonl"
