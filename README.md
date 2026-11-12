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

Milestones 1–4 done (durable: kill or Ctrl-C a run and `resume` it, also mid agent call): the CLI runs flows durably on SQLite, with gates, `resume` after a crash,
and `graph`; flow nodes call Claude Code (`ctx.agent.run`) through the local executor; and the
`implement-review` flow implements a plan in a git worktree, reviews it in a loop and asks you.

```bash
uv sync
mkdir -p ~/.flow-factory
cat > ~/.flow-factory/config.toml <<EOF
flow_paths = ["$PWD/flows"]
[isolation.local]
executor = "local"
[isolation.workspace-readwrite]
executor = "local"
[isolation.workspace-readonly]
executor = "local"
EOF
just demo-reset
uv run flow-factory run implement-review --project ~/scratch/ff-demo \
  --plan path/to/plan.mdx --key LIB-1
uv run flow-factory respond <run-id> --set decision=approve   # or reject --set note=...
```

`local` runs agents on your machine without isolation (sbx comes in milestone 5).

See:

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
