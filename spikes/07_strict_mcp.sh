#!/usr/bin/env bash
# ABOUTME: Spike 7: with --mcp-config + --strict-mcp-config, do only the listed MCP servers load?
# ABOUTME: Uses a tiny stdio MCP server from the official "everything" example vs the user's servers.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$HERE/../tmp/spike-out}"; mkdir -p "$OUT"
cd "${DEMO:-$HOME/scratch/floop-demo}"
CFG="$OUT/07-mcp.json"
cat > "$CFG" <<JSON
{"mcpServers":{"spikeecho":{"command":"python3","args":["$HERE/mcp_echo_server.py"]}}}
JSON
show() { python3 -c '
import json, sys
for l in open(sys.argv[1]):
    e = json.loads(l)
    if e.get("subtype") == "init":
        print("  mcp_servers:", [(m["name"], m["status"]) for m in e["mcp_servers"]])
        print("  mcp tools:", [t for t in e["tools"] if t.startswith("mcp__")])
    if e.get("type") == "result": print("  answer:", e["result"][:150].replace("\n", " "))
' "$1"; }
P='Call the spikeecho echo tool with text "hello" if you have it and reply with its output; otherwise reply NO_TOOL.'
echo "== --mcp-config only (not strict)"
claude -p "$P" --model haiku --mcp-config "$CFG" --allowedTools "mcp__spikeecho__echo" \
  --output-format stream-json --verbose </dev/null > "$OUT/07a.jsonl" 2>&1; show "$OUT/07a.jsonl"
echo "== --mcp-config + --strict-mcp-config"
claude -p "$P" --model haiku --mcp-config "$CFG" --strict-mcp-config --allowedTools "mcp__spikeecho__echo" \
  --output-format stream-json --verbose </dev/null > "$OUT/07b.jsonl" 2>&1; show "$OUT/07b.jsonl"
echo "== --strict-mcp-config with an empty config"
claude -p "Reply: ok" --model haiku --mcp-config '{"mcpServers":{}}' --strict-mcp-config \
  --output-format stream-json --verbose </dev/null > "$OUT/07c.jsonl" 2>&1; show "$OUT/07c.jsonl"
