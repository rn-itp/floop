#!/usr/bin/env bash
# ABOUTME: Builds a local sbx template for one project stack (only `java` so far): the stock claude
# ABOUTME: image plus that stack's toolchain. Projects pick it in config.toml [project."<path>"].
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STACK="${1:-}"
BUILD="floop-template-build"

case "$STACK" in
  java) TAG="${2:-floop-java:latest}" ;;
  *)
    echo "usage: $0 java [tag]" >&2
    echo "Python projects need no template: the stock image has Python and uv." >&2
    exit 2
    ;;
esac

cleanup() { sbx rm -f "$BUILD" </dev/null >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup

echo "==> creating $BUILD (no workspace)"
sbx create --no-input --no-progress --skills off --name "$BUILD" claude </dev/null

if [ "$STACK" = java ]; then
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

  echo "==> warming the Maven cache on demo/"
  sbx cp "$ROOT/demo" "$BUILD:/home/agent/floop-warm" </dev/null
  sbx exec -u root "$BUILD" chown -R agent:agent /home/agent/floop-warm </dev/null
  sbx exec -w /home/agent/floop-warm "$BUILD" mvn -B -q test </dev/null >/dev/null 2>&1
  sbx exec "$BUILD" rm -rf /home/agent/floop-warm </dev/null
fi

echo "==> saving template $TAG"
# save asks a question when the sandbox is running, and fails without a terminal.
sbx stop "$BUILD" </dev/null >/dev/null
sbx --no-input template save "$BUILD" "$TAG" </dev/null
echo "Template $TAG ready. In ~/.floop/config.toml:"
echo "  [project.\"<project path>\"]"
echo "  template = \"$TAG\""
