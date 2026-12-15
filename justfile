# ABOUTME: Commands for working on floop.
# ABOUTME: Run `just` to list them.

# List the commands
default:
    @just --list

# First-time setup, and a check to run at any time: tools, uv sync, config, a toy run.
# Never writes ~/.floop/config.toml. FLOOP_SETUP_SKIP_SMOKE=1 skips the floop list and toy run.
setup:
    scripts/setup.sh

# Setup check for floop contributors (run `just setup` first): .floop/flows/floop_dev trusted, host tools,
# the sbx template, gh login, vplan, the installed floop. Prints fixes; never writes or installs.
setup-dev:
    scripts/setup-dev.sh

# Scan the whole git history and the working tree for secrets (needs gitleaks)
secrets:
    gitleaks git --redact --no-banner .
    gitleaks dir --redact --no-banner .

# Install the git pre-commit hook that refuses commits with secrets (gitleaks)
hooks:
    ln -sf ../../scripts/git-hooks/pre-commit .git/hooks/pre-commit

# Create a scratch git repo from demo/ for flows to target (FORCE=1 to replace an existing one)
demo-reset target="~/scratch/floop-demo":
    scripts/demo_reset.sh {{target}}

# Build a local sbx template for a project stack (java: JDK 25 + Maven; java-node: also Node 24;
# python: the stock image plus just), optionally under another tag; or `custom <script> <tag>`
# (your own script, run as root); see config [project]
sbx-template stack="java" *args:
    scripts/sbx_template.sh {{stack}} {{args}}

# Unit tests (pure logic)
test-unit:
    uv run pytest -m unit

# Integration tests (real LangGraph, SQLite, files; without sbx)
test-integration:
    uv run pytest -m "integration and not sbx"

# End-to-end tests (the CLI as a subprocess; without sbx)
e2e:
    uv run pytest -m "e2e and not sbx"

# implement-review on a copy of the demo project in sbx, on Haiku (slow, costs money; not in `test`)
e2e-demo:
    uv run pytest -m demo

# The slow tests: Haiku durability e2e and everything in sbx (needs `just sbx-template`; not in `test`)
e2e-tests:
    uv run pytest -m "(slow or sbx) and not demo"

# All tests (without the slow, sbx and demo tests)
test:
    uv run pytest

# Lint and format check
lint:
    uv run ruff check . && uv run ruff format --check .

# Write the logo SVGs (docs/logo/) from src/floop/logo.py
logo:
    uv run python -m floop.logo
