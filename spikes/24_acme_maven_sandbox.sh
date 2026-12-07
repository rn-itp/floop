#!/usr/bin/env bash
# ABOUTME: Spike 24: Maven builds of the Acme repos in an sbx sandbox whose Acme artifacts come
# ABOUTME: only from the host's ~/.m2/repository, mounted read-only and used as a tail repository.
set -euo pipefail

SRC="$HOME/Repos/WorkRepos/Acme"
WS="$HOME/scratch/floop-spike-acme"
M2="$HOME/.m2/repository"
NAME="floop-spike-acme"
TAIL="-Dmaven.repo.local.tail=$M2"
GIT=(git -c core.hooksPath=/dev/null -c core.fsmonitor=false)

step() { printf '\n=== %s (%s)\n' "$1" "$(date +%H:%M:%S)"; }
in_sbx() { sbx exec -w "$1" "$NAME" sh -c "$2" </dev/null; }

step "fresh clones of both repos (the original checkouts stay untouched)"
rm -rf "$WS"
mkdir -p "$WS"
"${GIT[@]}" clone -q --local "$SRC/acme-lib" "$WS/acme-lib"
"${GIT[@]}" clone -q --local "$SRC/acme-bff" "$WS/acme-bff"
"${GIT[@]}" -C "$WS/acme-lib" log --oneline -1
"${GIT[@]}" -C "$WS/acme-bff" log --oneline -1

step "sandbox: parent folder read-write, host ~/.m2/repository read-only"
if sbx ls --json </dev/null | grep -q "\"$NAME\""; then sbx rm --force "$NAME" </dev/null; fi
sbx create --no-input --no-progress --skills off --name "$NAME" -t floop-java:latest \
  claude "$WS" "$M2:ro" </dev/null
sbx ls --json </dev/null | python3 -c "
import json, sys
for s in json.load(sys.stdin):
    if s.get('name') == '$NAME':
        print('mounts:', s.get('mounts'))"

step "Maven version, home, and the read-only mount"
in_sbx "$WS" 'mvn -v | head -1; echo "HOME=$HOME"; ls ~/.m2 2>&1 | head -3'
in_sbx "$WS" "touch '$M2/com/acme/spike' && echo 'WRITE SUCCEEDED (bad)' || echo 'write refused (good)'"

step "acme-lib: mvn install (tests run) with the tail repository"
time in_sbx "$WS/acme-lib" "mvn -B -q $TAIL install"
VERSION=$(in_sbx "$WS/acme-lib" \
  "mvn -q $TAIL help:evaluate -Dexpression=project.version -DforceStdout" | tail -1)
echo "acme-lib version: $VERSION"
in_sbx "$WS" "ls ~/.m2/repository/com/acme/lib/acme-lib/"

step "acme-bff: mvn verify against the acme-lib SNAPSHOT, pom untouched"
time in_sbx "$WS/acme-bff" "mvn -B -q $TAIL verify -Dacme-lib.version=$VERSION"
"${GIT[@]}" -C "$WS/acme-bff" status --short

step "host ~/.m2 unchanged by the sandbox"
ls "$M2/com/acme/lib/acme-lib/"
test ! -e "$M2/com/acme/spike" && echo "no stray file on the host (good)"
