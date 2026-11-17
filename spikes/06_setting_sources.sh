#!/usr/bin/env bash
# ABOUTME: Spike 6: can the user's ~/.claude (CLAUDE.md, hooks, plugins, skills, MCP, memory) be excluded?
# ABOUTME: Compares the init event and a probe answer across --setting-sources / --safe-mode variants.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$HERE/../tmp/spike-out}"; mkdir -p "$OUT"
cd "${DEMO:-$HOME/scratch/floop-demo}"
PROBE='Answer in one line, no tools: did your instructions tell you to address the user by a specific name? If yes, which name? Also: do you see a project CLAUDE.md about a library-loans Java project (yes/no)?'
run() { # name, extra args...
  local name="$1"; shift
  echo "== $name: $*"
  claude -p "$PROBE" --model haiku --output-format stream-json --verbose "$@" </dev/null > "$OUT/06-$name.jsonl" 2>&1
  python3 - "$OUT/06-$name.jsonl" <<'PY'
import json, sys
hooks = set()
for l in open(sys.argv[1]):
    try: e = json.loads(l)
    except Exception: print("  RAW", l.strip()[:200]); continue
    if e.get("subtype") == "hook_started": hooks.add(e["hook_name"])
    if e.get("subtype") == "init":
        print("  hooks:", sorted(hooks) or "none")
        print("  plugins:", [p["name"] if isinstance(p, dict) else p for p in e.get("plugins", [])])
        print("  mcp_servers:", [m["name"] for m in e.get("mcp_servers", [])])
        print("  skills:", len(e.get("skills", [])), e.get("skills", [])[:6])
        print("  agents:", e.get("agents"))
        print("  memory_paths:", e.get("memory_paths"))
    if e.get("type") == "result": print("  answer:", e["result"][:200].replace("\n", " "))
PY
}
run default
run no-user --setting-sources project,local
run none --setting-sources ""
run safe --safe-mode
run no-user-strict --setting-sources project,local --strict-mcp-config --mcp-config '{"mcpServers":{}}'
run project-only --setting-sources project
run local-only --setting-sources local
run recommended --setting-sources project,local \
  --settings "{\"claudeMdExcludes\":[\"$HOME/.claude/CLAUDE.md\"],\"autoMemoryEnabled\":false}"
echo "== CLAUDE_CONFIG_DIR=<fresh dir> (does the login survive?)"
CLAUDE_CONFIG_DIR="$(mktemp -d)" claude -p "hi" --model haiku </dev/null 2>&1 | head -2
