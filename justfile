# ABOUTME: Commands for working on flow-factory.
# ABOUTME: Run `just` to list them.

# List the commands
default:
    @just --list

# Create a scratch git repo from demo/ for flows to target (FORCE=1 to replace an existing one)
demo-reset target="~/scratch/ff-demo":
    scripts/demo_reset.sh {{target}}

# Build the local sbx template sandboxes are created from (JDK 25, Maven, your git identity)
sbx-template tag="flow-factory-java:latest":
    scripts/sbx_template.sh {{tag}}

# Unit tests (pure logic)
test-unit:
    uv run pytest -m unit

# Integration tests (real LangGraph, SQLite, files)
test-integration:
    uv run pytest -m integration

# End-to-end tests (the CLI as a subprocess)
e2e:
    uv run pytest -m e2e

# implement-review on a copy of the demo project, on Haiku (slow, costs money; not in `test`)
e2e-demo:
    uv run pytest -m demo

# The slow tests: Haiku durability e2e and everything in sbx (needs `just sbx-template`; not in `test`)
e2e-tests:
    uv run pytest -m "slow or sbx"

# All tests (without the slow, sbx and demo tests)
test:
    uv run pytest

# Lint and format check
lint:
    uv run ruff check . && uv run ruff format --check .
