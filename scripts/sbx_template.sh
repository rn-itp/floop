#!/usr/bin/env bash
# ABOUTME: Builds a local sbx template: the stock claude image plus one stack's toolchain (`java`, `java-node`,
# ABOUTME: `python`) or your own script (`custom`). Projects pick it in config.toml [project."<path>"].
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STACK="${1:-}"
BUILD="floop-template-build"

NODE_MAJOR=24
JUST_VERSION=1.59.0

usage() {
  echo "usage: $0 java|java-node|python [tag]" >&2
  echo "       $0 custom <script> <tag>" >&2
  echo "The stock image has Python and uv; \`python\` adds just (for a --test-cmd that uses it)." >&2
  echo "\`custom\` runs your own shell script as root in the stock image and saves it under <tag>." >&2
  exit 2
}

case "$STACK" in
  java) TAG="${2:-floop-java:latest}" ;;
  java-node) TAG="${2:-floop-java-node:latest}" ;;
  python) TAG="${2:-floop-python:latest}" ;;
  custom)
    SCRIPT="${2:-}"
    TAG="${3:-}"
    if [ -z "$SCRIPT" ] || [ -z "$TAG" ]; then usage; fi
    if [ ! -f "$SCRIPT" ]; then
      echo "no script at $SCRIPT" >&2
      exit 2
    fi
    ;;
  *) usage ;;
esac

WARM="$(mktemp -d)"
cleanup() { sbx rm -f "$BUILD" </dev/null >/dev/null 2>&1 || true; }
trap 'cleanup; rm -rf "$WARM"' EXIT
cleanup

echo "==> creating $BUILD (no workspace)"
sbx create --no-input --no-progress --skills off --name "$BUILD" claude </dev/null

if [ "$STACK" = java ] || [ "$STACK" = java-node ]; then
  echo "==> installing JDK 25 and Maven (a few minutes)"
  # The image runs `apt-get update` when it boots; wait for it to release the apt lock.
  sbx exec -u root "$BUILD" sh -c '
    set -e
    while pgrep -x apt-get >/dev/null; do sleep 2; done
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
      openjdk-25-jdk-headless maven >/dev/null
    # Without this, Java trusts no certificate and Maven cannot download anything.
    update-ca-certificates -f >/dev/null 2>&1
  ' </dev/null

  echo "==> warming the Maven cache on demo/ as committed"
  # Agents can write the working tree's demo/; a poisoned pom.xml would end up in the cache
  # every sandbox from this template shares. So the committed demo/ (HEAD) is used.
  git -C "$ROOT" -c core.hooksPath=/dev/null -c core.fsmonitor=false archive HEAD demo \
    | tar -x -C "$WARM"
  sbx cp "$WARM/demo" "$BUILD:/home/agent/floop-warm" </dev/null
  sbx exec -u root "$BUILD" chown -R agent:agent /home/agent/floop-warm </dev/null
  sbx exec -w /home/agent/floop-warm "$BUILD" mvn -B -q test </dev/null >/dev/null 2>&1
  sbx exec "$BUILD" rm -rf /home/agent/floop-warm </dev/null
fi

if [ "$STACK" = java-node ]; then
  echo "==> installing Node.js $NODE_MAJOR (latest release, checksum verified)"
  # The official build: Debian's nodejs is older than projects ask for (engines >= 22).
  sbx exec -u root "$BUILD" sh -c "
    set -e
    case \$(dpkg --print-architecture) in
      amd64) ARCH=x64 ;; arm64) ARCH=arm64 ;; *) echo unsupported architecture >&2; exit 1 ;;
    esac
    BASE=https://nodejs.org/dist/latest-v$NODE_MAJOR.x
    cd /tmp
    curl -fsSLO \$BASE/SHASUMS256.txt
    FILE=\$(grep -o \"node-v[0-9.]*-linux-\$ARCH.tar.gz\" SHASUMS256.txt | head -1)
    curl -fsSLO \$BASE/\$FILE
    grep \" \$FILE\\\$\" SHASUMS256.txt | sha256sum -c -
    tar -xzf \$FILE -C /usr/local --strip-components=1
    rm -f \$FILE SHASUMS256.txt
    node --version
  " </dev/null
fi

if [ "$STACK" = python ]; then
  echo "==> installing just $JUST_VERSION"
  # The PyPI build of just: uv is in the stock image, so no apt source or curl is needed.
  # Root's uv gets its own cache: HOME is /home/agent, and a root-owned ~/.cache/uv in the image
  # makes every `uv run` of the agent user fail with "Permission denied".
  sbx exec -u root "$BUILD" sh -c "
    UV_CACHE_DIR=/tmp/uv-root-cache UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin \\
      uv tool install rust-just==$JUST_VERSION
    rm -rf /tmp/uv-root-cache
    just --version
  " </dev/null
fi

if [ "$STACK" = custom ]; then
  echo "==> running $SCRIPT as root"
  sbx cp "$SCRIPT" "$BUILD:/tmp/floop-custom.sh" </dev/null
  sbx exec -u root "$BUILD" sh -c '
    # The image runs `apt-get update` when it boots; wait for it to release the apt lock.
    while pgrep -x apt-get >/dev/null; do sleep 2; done
    bash /tmp/floop-custom.sh
    status=$?
    rm -f /tmp/floop-custom.sh
    exit $status
  ' </dev/null
fi

echo "==> saving template $TAG"
# save asks a question when the sandbox is running, and fails without a terminal.
sbx stop "$BUILD" </dev/null >/dev/null
sbx --no-input template save "$BUILD" "$TAG" </dev/null
echo "Template $TAG ready. In ~/.floop/config.toml:"
echo "  [project.\"<project path>\"]"
echo "  template = \"$TAG\""
