# flow-factory

A small, fully local "software factory". It runs **flows**: chains of agent calls (a local coding
agent CLI with a role, such as implementer or reviewer), deterministic steps, review loops and
human approval gates. Built on LangGraph with SQLite checkpoints, so a run survives crashes and a
gate can wait for days.

First flow: `implement ⇄ review → human check`, starting from a visual plan (`plan.mdx`) and a Jira
key.

## Ground rules

1. **The factory is generic.** It runs flows and knows nothing about "approve", branches, plans or
   Jira. Flow-specific things go in through flow arguments, gate answer schemas and artifacts.
2. **Security lives in `~/.flow-factory/`, never in a repo.** Flows name an isolation profile; your
   machine config decides what it means (sbx, docker, local) and sets a floor (`min_executor`).

## Status

Milestones 1–5 done: the CLI runs flows durably on SQLite, with gates and `resume` (also after
a kill or Ctrl-C mid agent call); flow nodes call Claude Code (`ctx.agent.run`) through an
executor; the `implement-review` flow implements a plan in a git worktree, reviews it in a loop
and asks you; and agents, tests and git run in Docker Sandboxes (sbx).

Quick start (the full steps are in [`docs/setup.md`](docs/setup.md)):

```bash
uv sync
uv tool install --editable .     # flow-factory on your PATH
sbx secret set anthropic         # once: agents in sandboxes log in with it
mkdir -p ~/.flow-factory         # then write ~/.flow-factory/config.toml, see docs/setup.md
flow-factory list                # the flows, what they do and their arguments
flow-factory run implement-review --project ~/scratch/ff-demo \
  --plan path/to/plan.mdx --key LIB-1 --test-cmd "mvn -B -q test"
flow-factory respond <run-id> --set decision=approve   # or reject --set note=...
```

[`docs/usage.md`](docs/usage.md) covers writing a plan, following a run, answering gates, `resume`
and `delete`.

Projects without a `[project."<path>"]` table use the stock sbx image (Python and uv, no Java).
sbx needs the global `anthropic` secret (`sbx secret ls`), which agents log in with. Each project
gets one sandbox per isolation profile (`ff-<project>-<hash>-<profile>`, see `sbx ls`); remove one
with `sbx rm` to start it fresh. `executor = "local"` runs everything on your machine without
isolation, for debugging the factory (`min_executor = "sbx"` refuses it).

See:

- [`docs/explainers/index.html`](docs/explainers/index.html): visual explainers (open in a browser):
  how a run flows, architecture and isolation, setup, day-to-day usage, writing a new flow
- [`docs/examples/flows/`](docs/examples/flows/): example flows from that explainer, with their tests
- [`docs/setup.md`](docs/setup.md): installing, sbx and `config.toml`
- [`docs/usage.md`](docs/usage.md): writing a plan, running, following and answering a run
- [`docs/design.md`](docs/design.md): every decision and its reasoning (source of truth)
- [`docs/milestones.md`](docs/milestones.md): build order, with "done when" checks
- [`docs/spikes.md`](docs/spikes.md): open questions for milestone 0
- [`docs/improvements.md`](docs/improvements.md): backlog after milestone 5

Runs on macOS and Linux/WSL.

## Demo target project

`demo/` is a small Java 25 / Maven project (library loans) for flows to work on. It is a plain
folder here; flows need their target to be its own git repo, so make a scratch copy:

```bash
just demo-reset                 # → ~/scratch/ff-demo, git repo with a baseline commit on main
FORCE=1 just demo-reset         # replace an existing copy (deletes its worktrees and branches)
```

Needs a JDK 25 and Maven (`mvn -B -q test` must pass clean).
