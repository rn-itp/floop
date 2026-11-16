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

```bash
uv sync
just sbx-template java # once: a sandbox image with JDK 25 + Maven, for Java projects
mkdir -p ~/.flow-factory
cat > ~/.flow-factory/config.toml <<EOF
flow_paths = ["$PWD/flows"]
min_executor = "sbx"
[isolation.workspace-readwrite]
executor = "sbx"
[isolation.workspace-readonly]
executor = "sbx"
mount = "readonly"
[project."~/scratch/ff-demo"]
template = "flow-factory-java:latest"
env = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }   # optional: variables for every command of this project
EOF
just demo-reset
uv run flow-factory list   # the flows, what they do and their arguments
uv run flow-factory run implement-review --project ~/scratch/ff-demo \
  --plan path/to/plan.mdx --key LIB-1 --test-cmd "mvn -B -q test"
uv run flow-factory respond <run-id> --set decision=approve   # or reject --set note=...
uv run flow-factory delete <run-id>...   # removes runs entirely (--force kills a running one, --yes skips the question, --dry-run lists only)
uv run flow-factory delete --older-than 30d   # removes done runs not updated for 30d (also 12h, 45m); --include-failed adds failed and dead
```

Projects without a `[project."<path>"]` table use the stock sbx image (Python and uv, no Java).
sbx needs the global `anthropic` secret (`sbx secret ls`), which agents log in with. Each project
gets one sandbox per isolation profile (`ff-<project>-<hash>-<profile>`, see `sbx ls`); remove one
with `sbx rm` to start it fresh. `executor = "local"` runs everything on your machine without
isolation, for debugging the factory (`min_executor = "sbx"` refuses it).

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
