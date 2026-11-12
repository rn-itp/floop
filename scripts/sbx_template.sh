#!/usr/bin/env bash
# ABOUTME: Builds the local sbx template that flow-factory sandboxes are created from: the claude kit
# ABOUTME: image plus JDK 25, Maven, Java's CA store, your git identity and a Maven cache warmed on demo/.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="${1:-flow-factory-java:latest}"
BUILD="ff-template-build"
GIT_NAME="$(git -C "$ROOT" config user.name || true)"
GIT_EMAIL="$(git -C "$ROOT" config user.email || true)"
if [ -z "$GIT_NAME" ] || [ -z "$GIT_EMAIL" ]; then
  echo "Set git user.name and user.email first: commits in the sandbox use them." >&2
  exit 1
fi

cleanup() { sbx rm -f "$BUILD" </dev/null >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup

echo "==> creating $BUILD (no workspace)"
sbx create --no-input --no-progress --skills off --name "$BUILD" claude </dev/null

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

echo "==> git identity: $GIT_NAME <$GIT_EMAIL>"
sbx exec "$BUILD" git config --global user.name "$GIT_NAME" </dev/null
sbx exec "$BUILD" git config --global user.email "$GIT_EMAIL" </dev/null

echo "==> warming the Maven cache on demo/"
sbx cp "$ROOT/demo" "$BUILD:/home/agent/ff-warm" </dev/null
sbx exec -u root "$BUILD" chown -R agent:agent /home/agent/ff-warm </dev/null
sbx exec -w /home/agent/ff-warm "$BUILD" mvn -B -q test </dev/null >/dev/null 2>&1
sbx exec "$BUILD" rm -rf /home/agent/ff-warm </dev/null

echo "==> saving template $TAG"
# save asks a question when the sandbox is running, and fails without a terminal.
sbx stop "$BUILD" </dev/null >/dev/null
sbx --no-input template save "$BUILD" "$TAG" </dev/null
echo "Template $TAG ready. Use it in ~/.flow-factory/config.toml: template = \"$TAG\""
