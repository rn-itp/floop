#!/usr/bin/env bash
# ABOUTME: Setup check for floop contributors (`just setup-dev`): the floop-dev flow's trust and config,
# ABOUTME: gh, vplan and the installed floop. Prints a fix for each gap; never writes or installs.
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

echo "==> config ($CONFIG)"
if [ ! -f "$CONFIG" ] || ! has uv; then
  echo "  no config or no uv: run \`just setup\` first"
  exit 1
fi
CHECK='
import sys
from pathlib import Path
from floop.config import ConfigError, factory_home, load_config
from floop.trust import is_trusted

root = Path(sys.argv[1]).resolve()
try:
    config = load_config(factory_home())
except ConfigError as exc:
    sys.exit(f"  INVALID  {exc}\n           fix: run `just setup` first")
failed = False

def ok(text):
    print(f"  ok       {text}")

def missing(text, fix):
    global failed
    failed = True
    print(f"  MISSING  {text}\n           fix: {fix}")

dev = root / ".floop" / "flows" / "floop_dev"
if not dev.is_dir():
    missing(f"{dev}", "run this script from a floop checkout that has .floop/flows/floop_dev")
elif is_trusted(config, root):
    ok(f"{root} is a trusted project (floop finds {dev.name} there)")
else:
    missing(f"{root} trusted", f"floop trust {root.as_posix()}")

needed = [t for t in ("gh", "git") if t not in config.host_tools]
if needed:
    names = ", ".join(f"\"{t}\"" for t in needed)
    missing("host_tools: gh, git", f"add {names} to host_tools (floop-dev reads issues, pushes, opens PRs)")
else:
    ok("host_tools: gh, git")
if "vplan" in config.host_tools:
    ok("host_tools: vplan")
else:
    print("  optional vplan in host_tools: the plan gate then shows the rendered page, not the .mdx")

profile = config.isolation.get("workspace-readwrite")
if profile is None or profile.executor != "sbx":
    ok("no sbx for workspace-readwrite: no template needed")
elif config.template_for(root):
    ok(f"sbx template for this repo: {config.template_for(root)}")
else:
    missing(
        "sbx template for this repo (the stock image has no just)",
        f"add [project.\"{root.as_posix()}\"] template = \"floop-python:latest\" "
        "and build it: just sbx-template python",
    )
sys.exit(1 if failed else 0)
'
if ! uv run --quiet python -c "$CHECK" "$ROOT"; then FAILED=1; fi

echo "==> tools and logins"
if ! has gh; then
  missing gh "install gh: https://cli.github.com/"
elif gh auth status >/dev/null 2>&1; then
  ok "gh (logged in)"
else
  missing "gh login" "gh auth login"
fi
if has vplan; then
  ok "vplan"
else
  echo "  optional vplan: renders the plan page at the plan gate; npm i -g vplan"
fi
FLOOP_BIN="$(command -v floop || true)"
if [ -z "$FLOOP_BIN" ]; then
  missing "installed floop" "uv tool install --editable ."
elif [[ "$FLOOP_BIN" == "$ROOT"/* ]]; then
  missing "installed floop (this one is $FLOOP_BIN)" \
    "uv tool install --editable . ; runs on floop use it, not the repo's .venv (#36)"
else
  ok "floop ($FLOOP_BIN)"
fi
exit "$FAILED"
