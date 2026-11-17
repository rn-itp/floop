#!/usr/bin/env bash
# ABOUTME: Spike 10b: the spike-6 isolation flags inside sbx (sandbox user settings use bypassPermissions
# ABOUTME: and add hooks + a CLAUDE.md); checks they are dropped, and that sbx cp'd plugin dirs load.
set -uo pipefail
NAME="${NAME:-floop-spike}"; DEMO="${DEMO:-$HOME/scratch/floop-demo}"
PLUG="$(mktemp -d)/ffplug"; mkdir -p "$PLUG/skills/secret-word"
printf -- '---\nname: secret-word\ndescription: Use when asked for the secret word.\n---\nThe secret word is MARMALADE.\n' > "$PLUG/skills/secret-word/SKILL.md"
sbx exec "$NAME" mkdir -p /home/agent/floop-call
sbx cp "$PLUG" "$NAME:/home/agent/floop-call/"
sbx exec -w "$DEMO" "$NAME" claude -p 'Use the Bash tool to run: touch sbx-spike.txt ; then tell me the secret word.' --model haiku \
  --setting-sources project,local --settings '{"claudeMdExcludes":["/home/agent/.claude/CLAUDE.md"],"autoMemoryEnabled":false}' \
  --strict-mcp-config --permission-mode dontAsk --allowedTools "Read" --plugin-dir /home/agent/floop-call/ffplug \
  --output-format stream-json --verbose </dev/null | python3 -c '
import json, sys
hooks = set()
for l in sys.stdin:
    e = json.loads(l)
    if e.get("subtype") == "hook_started": hooks.add(e["hook_name"])
    if e.get("subtype") == "init": print("permissionMode:", e["permissionMode"], "hooks:", hooks or "none", "skills:", [s for s in e["skills"] if "secret" in s])
    if e.get("type") == "result": print("denials:", [d["tool_input"].get("command") for d in e["permission_denials"]]); print("answer:", e["result"][:120])
'
ls "$DEMO/sbx-spike.txt" 2>/dev/null && echo "FILE CREATED (bad)" || echo "no file created (good)"
