# Working on floop

Read `docs/design.md` before changing anything. It is the source of truth; if your work changes a
decision, update it in the same commit. The backlog is the GitHub issues of
[rn-itp/floop](https://github.com/rn-itp/floop/issues): work issue by issue, and file new
improvements there (generic wording; no project or client names).

## Rules

- **TDD.** Failing test first, then the minimal code, then refactor. Unit, integration and e2e
  tests are all required.
- **No mocks, fakes or scripted agents.** Logic that needs many scenarios (ledger, routing) lives
  in pure functions with unit tests. Anything touching an LLM, git, SQLite or a sandbox is tested
  against the real thing.
- **Integration and e2e tests use Haiku** and short, tightly worded prompts. Keep them cheap.
- **Test output must be clean**: no warnings, no stray logs. If a log is expected, assert on it.
- Every code file starts with two `# ABOUTME: ` comment lines saying what the file does.
- **The factory is generic.** Do not add flow-specific concepts (approve, branch, plan, Jira) to
  the factory. Use flow arguments, gate schemas and artifacts.
- **Security settings never come from a repo or a flow**, only from `~/.floop/config.toml`.
- **Flow state holds small structured data only.** Big data goes into write-once, per-round
  artifact files, stored as paths relative to the run folder.
- **Everything that runs project code goes through an `Executor`** (agent calls, tests, git). Host
  git uses `-c core.hooksPath=/dev/null -c core.fsmonitor=false -c commit.gpgsign=false -c
  tag.gpgsign=false` (`floop.git.GIT_SAFETY`).
- Paths via `pathlib` only; must work on macOS and Linux/WSL.
- Never use LangGraph's `draw_mermaid_png()` default (it calls mermaid.ink). Nothing leaves the
  machine.
- Pin LangGraph and `langgraph-checkpoint-sqlite` to exact versions.

## Commands

- `uv sync`: install (Python 3.12, pinned deps from `uv.lock`)
- `just setup`, then `just setup-dev`: check the setup for working on floop with the floop-dev flow
- `just test-unit`, `just test-integration`, `just e2e`, `just test` (all)
- `just e2e-tests`: the slow Haiku e2e tests and the sbx tests (~3 min; not part of `just test`)
- `just sbx-template java`: build the Java sbx template (JDK 25, Maven) the demo e2e uses
- `just e2e-demo`: implement-review on a copy of the demo project in sbx (Haiku, ~1.5 min, costs money;
  not part of `just test`)
- `just lint`: `ruff check` + `ruff format --check`
- `just secrets`: gitleaks over the whole history and the working tree; `just hooks` installs the
  pre-commit hook that refuses staged secrets
- `uv run floop …`: the CLI. `FLOOP_HOME` overrides `~/.floop`.

## Runs on floop itself

- Work on a GitHub issue with `floop run floop-dev --issue <N>` (optionally `--description
  @notes.md`): it plans, reviews, implements and opens a draft PR. The run is `floop-<N>`.
  `just setup-dev` checks what it needs (`flows/dev` on `flow_paths`, `gh` and `git` in
  `host_tools`; `vplan` is optional, for the rendered plan page).
- Every other run key starts with `floop-` too: implement-review with `--key floop-<short-name>`
  (`floop-uv-cache`). implement-review uses the key as the run's alias, branch name and commit
  prefix.
- Start, resume and answer these runs with the installed `floop`, not `uv run floop`: the two
  run from different Python environments and pick different sandboxes (#36).

## Scratch

Plans and notes go in `tmp/` (gitignored). Spike scripts go in `spikes/`.
