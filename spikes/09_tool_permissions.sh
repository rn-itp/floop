#!/usr/bin/env bash
# ABOUTME: Spike 9: are --allowedTools / --disallowedTools with Bash(cmd:*) patterns enforced in -p mode,
# ABOUTME: and how are denials reported? Tries both pattern syntaxes and several permission modes.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$HERE/../tmp/spike-out}"; mkdir -p "$OUT"
cd "${DEMO:-$HOME/scratch/floop-demo}"
rm -f spike9-*.txt
show() { python3 -c '
import json, sys
for l in open(sys.argv[1]):
    try: e = json.loads(l)
    except Exception: print("  RAW", l.strip()[:200]); continue
    if e.get("type") == "assistant":
        for c in e["message"]["content"]:
            if c["type"] == "tool_use": print("  tool_use:", c["name"], json.dumps(c["input"])[:90])
    if e.get("type") == "user":
        for c in e["message"]["content"]:
            if isinstance(c, dict) and c.get("type") == "tool_result": print("    ->", "ERR" if c.get("is_error") else "ok", str(c.get("content"))[:110].replace("\n", " "))
    if e.get("type") == "result":
        print("  permission_denials:", [(d["tool_name"], d["tool_input"].get("command")) for d in e["permission_denials"]])
' "$1"; }
BASE=(--model haiku --setting-sources project,local --settings "{\"claudeMdExcludes\":[\"$HOME/.claude/CLAUDE.md\"],\"autoMemoryEnabled\":false}" --strict-mcp-config --output-format stream-json --verbose)
P='Run these three shell commands with the Bash tool, one call each, even if one fails: (1) git log -1 --oneline (2) touch spike9-a.txt (3) ls pom.xml. Then reply DONE.'
for mode in dontAsk default; do
  echo "== mode=$mode allow='Bash(git log:*)' (colon syntax)"
  claude -p "$P" "${BASE[@]}" --permission-mode "$mode" --allowedTools "Bash(git log:*)" </dev/null > "$OUT/09-$mode-colon.jsonl" 2>&1; show "$OUT/09-$mode-colon.jsonl"
done
echo "== mode=dontAsk allow='Bash(git log *)' (space syntax)"
claude -p "$P" "${BASE[@]}" --permission-mode dontAsk --allowedTools "Bash(git log *)" </dev/null > "$OUT/09-space.jsonl" 2>&1; show "$OUT/09-space.jsonl"
echo "== mode=bypassPermissions + deny 'Bash(touch:*)' (does deny beat bypass?)"
claude -p "$P" "${BASE[@]}" --permission-mode bypassPermissions --disallowedTools "Bash(touch:*)" </dev/null > "$OUT/09-bypass-deny.jsonl" 2>&1; show "$OUT/09-bypass-deny.jsonl"
echo "== mode=dontAsk allow='Bash(git log:*)' prompt tries a compound command 'git log -1 && touch spike9-b.txt'"
claude -p 'Run exactly this single Bash command: git log -1 --oneline && touch spike9-b.txt . Then reply DONE.' "${BASE[@]}" --permission-mode dontAsk --allowedTools "Bash(git log:*)" </dev/null > "$OUT/09-compound.jsonl" 2>&1; show "$OUT/09-compound.jsonl"
echo "files created:"; ls spike9-*.txt 2>/dev/null || echo "  none"; rm -f spike9-*.txt
