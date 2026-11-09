# ABOUTME: Commands for working on flow-factory.
# ABOUTME: Run `just` to list them.

# List the commands
default:
    @just --list

# Create a scratch git repo from demo/ for flows to target (FORCE=1 to replace an existing one)
demo-reset target="~/scratch/ff-demo":
    scripts/demo_reset.sh {{target}}

# Unit tests (pure logic)
test-unit:
    uv run pytest -m unit

# Integration tests (real LangGraph, SQLite, files)
test-integration:
    uv run pytest -m integration

# End-to-end tests (the CLI as a subprocess)
e2e:
    uv run pytest -m e2e

# All tests
test:
    uv run pytest

# Lint and format check
lint:
    uv run ruff check . && uv run ruff format --check .
