#!/usr/bin/env bash
# ABOUTME: First-time setup and check (`just setup`): tools and logins, uv sync, the factory config
# ABOUTME: (checked with floop's loader, never written here) and a short toy run. Safe to run again.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
FLOOP_DIR="${FLOOP_HOME:-$HOME/.floop}"
CONFIG="$FLOOP_DIR/config.toml"
FAILED=0

ok() { echo "  ok       $1"; }
missing() {
  echo "  MISSING  $1"
  echo "           fix: $2"
  FAILED=1
}
has() { command -v "$1" >/dev/null 2>&1; }

echo "==> tools and logins (docs/setup.md \"Prerequisites\")"
for tool in "git|install git" "uv|install uv: https://docs.astral.sh/uv/" \
  "just|install just: https://just.systems/"; do
  name="${tool%%|*}"
  if has "$name"; then ok "$name"; else missing "$name" "${tool#*|}"; fi
done

if ! has claude; then
  missing claude "install Claude Code and log in on a subscription (\`claude\` works in your terminal)"
elif claude auth status 2>/dev/null | grep -q '"loggedIn": true'; then
  ok "claude (logged in)"
else
  missing "claude login" "run \`claude\` and log in on a subscription"
fi

if ! has sbx; then
  missing sbx "install Docker Sandboxes (sbx); see docs/setup.md \"sbx\""
elif sbx secret ls </dev/null 2>/dev/null | grep -Eq '^\(global\)[[:space:]]+service[[:space:]]+anthropic'; then
  ok "sbx (global anthropic secret)"
else
  missing "sbx secret" "sbx secret set anthropic   (then \`sbx secret ls\` shows it)"
fi

if has gh; then
  ok "gh (only for flows that open PRs; check its login yourself: gh auth status)"
else
  echo "  optional gh: only for flows that open PRs (host_tools); https://cli.github.com/"
fi

echo "==> uv sync"
if has uv; then
  if uv sync --quiet; then ok "uv sync"; else missing "uv sync" "see the uv output above"; fi
else
  echo "  skipped: no uv"
fi

echo "==> sbx templates"
echo "  not built here. A project without a \`template\` uses the stock sbx image (Python and uv);"
echo "  see docs/setup.md \"Templates\" to build your own."

echo "==> config"
if [ ! -f "$CONFIG" ]; then
  echo "  no config at $CONFIG. Make it with the user; this script never writes it."
  echo
  cat "$ROOT/docs/setup-agent.md"
  exit 1
fi
if ! has uv; then
  echo "  skipped: no uv"
  exit 1
fi
CHECK='
import sys
from floop.config import ConfigError, factory_home, load_config
try:
    load_config(factory_home())
except ConfigError as exc:
    sys.exit(f"  INVALID  {exc}")
'
if ! uv run --quiet python -c "$CHECK" 2>&1; then
  echo "           fix: edit the file; every key is in docs/setup.md, section \"~/.floop/config.toml\""
  exit 1
fi
ok "config: $CONFIG is valid"

echo "==> smoke check"
if [ -n "${FLOOP_SETUP_SKIP_SMOKE:-}" ]; then
  echo "  smoke check skipped (FLOOP_SETUP_SKIP_SMOKE)"
  exit "$FAILED"
fi
LIST="$(uv run --quiet floop list 2>&1)"
LIST_STATUS=$?
echo "$LIST"
if [ "$LIST_STATUS" -ne 0 ]; then
  missing "floop list" "fix the flow errors above"
  exit 1
fi
# The toy flow calls no LLM and runs no project code: it counts, then waits at a gate.
if ! echo "$LIST" | grep -Eq '^toy([[:space:]]|$)'; then
  echo "  toy run skipped: the toy flow is not a general flow (until #37, link it: mkdir -p $FLOOP_DIR/flows && ln -s $ROOT/flows/examples/toy $FLOOP_DIR/flows/toy)"
  exit "$FAILED"
fi
RUN="$(uv run --quiet floop run toy --rounds 1 2>&1)"
RUN_STATUS=$?
RUN_ID="$(echo "$RUN" | sed -n 's/^run \([^ ]*\).*/\1/p' | head -1)"
if [ "$RUN_STATUS" -ne 0 ] || [ -z "$RUN_ID" ]; then
  echo "$RUN"
  missing "toy run" "see the output above"
  exit 1
fi
if uv run --quiet floop delete "$RUN_ID" --yes >/dev/null 2>&1; then
  ok "toy run $RUN_ID reached its gate; deleted"
else
  missing "toy run cleanup" "floop delete $RUN_ID"
fi
exit "$FAILED"
