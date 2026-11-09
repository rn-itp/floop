#!/usr/bin/env bash
# ABOUTME: Runs a LangGraph spike script with pinned versions via uv (nothing installed globally).
# ABOUTME: Usage: ./run_lg.sh 15_draw_ascii.py [args]
cd "$(dirname "$0")"
exec uv run --quiet --no-project --python 3.12 --with langgraph==1.2.20 --with langgraph-checkpoint-sqlite==3.1.3 --with grandalf==0.8 python "$@"
