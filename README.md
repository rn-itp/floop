<p align="center">
<img src="docs/logo/floop.svg" alt="floop">
</p>

# floop

A small, fully local "software factory". It runs **flows**: chains of agent calls (a local coding
agent CLI with a role, such as implementer or reviewer), deterministic steps, review loops and
human approval gates. Built on LangGraph with SQLite checkpoints, so a run survives crashes and a
gate can wait for days.

First flow: `implement ⇄ review → human check`, starting from a visual plan (`plan.mdx`) and a Jira
key.

## Explainers

Visual, interactive pages about floop. GitHub shows HTML as source, so clone the repo and open
[`docs/explainers/index.html`](docs/explainers/index.html) in a browser. They load nothing from the
network.

| | |
|---|---|
| **Start here:** [index](docs/explainers/index.html)<br>[![index](docs/explainers/img/index.png)](docs/explainers/index.html) | **1.** [Architecture & isolation](docs/explainers/architecture.html)<br>[![architecture](docs/explainers/img/architecture.png)](docs/explainers/architecture.html) |
| **2.** [Setup walkthrough](docs/explainers/setup.html)<br>[![setup](docs/explainers/img/setup.png)](docs/explainers/setup.html) | **3.** [Day-to-day usage](docs/explainers/usage.html)<br>[![usage](docs/explainers/img/usage.png)](docs/explainers/usage.html) |
| **4.** [Example flows](docs/explainers/example-flows.html): one repo, then two<br>[![example flows](docs/explainers/img/example-flows.png)](docs/explainers/example-flows.html) | **5.** [Writing a new flow](docs/explainers/new-flow.html)<br>[![new flow](docs/explainers/img/new-flow.png)](docs/explainers/new-flow.html) |

## Ground rules

1. **The factory is generic.** It runs flows and knows nothing about "approve", branches, plans or
   Jira. Flow-specific things go in through flow arguments, gate answer schemas and artifacts.
2. **Security lives in `~/.floop/`, never in a repo.** Flows name an isolation profile; your
   machine config decides what it means (sbx, docker, local) and sets a floor (`min_executor`).

## Status

Milestones 1–6 done (6.5, publish and install, comes after milestone 7):

- the CLI runs flows durably on SQLite, with gates and `resume` (also after a kill or Ctrl-C
  mid agent call);
- flow nodes call Claude Code (`ctx.agent.run`) through an executor;
- the `implement-review` flow implements a plan in a git worktree, reviews it in a loop and asks
  you;
- agents, tests and git run in Docker Sandboxes (sbx);
- `floop tui` shows every run in the terminal: follow a run, answer its gate, resume or delete
  it;
- `floop sleep` stops the running runs safely before you close the lid, and `floop wake`
  continues them.

Milestone 7 (personal workflows for Acme and Trellis) is in progress.

Quick start (the full steps are in [`docs/setup.md`](docs/setup.md)):

```bash
just setup                # tools and logins, uv sync, checks ~/.floop/config.toml
uv tool install --editable .     # floop on your PATH
sbx secret set anthropic         # once: agents in sandboxes log in with it
# no config yet? `just setup` prints docs/setup-agent.md: make the file with it, then run it again
floop list                # the flows, what they do and their arguments
floop run implement-review --project ~/scratch/floop-demo \
  --plan path/to/plan.mdx --key LIB-1 --test-cmd "mvn -B -q test"
floop respond lib-1 --set decision=approve   # the run's name or id; or reject --set note=...
floop tui                 # every run in one screen; or: floop status
floop sleep               # before you close the lid; the next morning: floop wake
```

[`docs/usage.md`](docs/usage.md) covers writing a plan, following a run (also in `floop tui`),
answering gates, `resume`, `sleep` and `wake`, and `delete`.

Projects without a `[project."<path>"]` table use the stock sbx image (Python and uv, no Java).
sbx needs the global `anthropic` secret (`sbx secret ls`), which agents log in with. Each project
gets one sandbox per isolation profile (`floop-<project>-<hash>-<profile>`, see `sbx ls`); remove one
with `sbx rm` to start it fresh. `executor = "local"` runs everything on your machine without
isolation, for debugging the factory (`min_executor = "sbx"` refuses it).

See:

- [`docs/explainers/index.html`](docs/explainers/index.html): the visual explainers above:
  architecture and isolation, setup, day-to-day usage, example flows, writing a new flow
- [`docs/examples/flows/`](docs/examples/flows/): example flows from that explainer, with their tests
- [`docs/setup.md`](docs/setup.md): installing, sbx and `config.toml`
- [`docs/usage.md`](docs/usage.md): writing a plan, running, following and answering a run
- [`docs/design.md`](docs/design.md): every decision and its reasoning (source of truth)
- [`docs/milestones.md`](docs/milestones.md): build order, with "done when" checks
- [`docs/spikes.md`](docs/spikes.md): the spikes: small experiments that settled a question
  before code depended on it (historical; the design cites them by number)
- [`docs/improvements.md`](docs/improvements.md): the backlog: what the milestones leave out, and
  known gaps

Runs on macOS and Linux/WSL.

## Demo target project

`demo/` is a small Java 25 / Maven project (library loans) for flows to work on. It is a plain
folder here; flows need their target to be its own git repo, so make a scratch copy:

```bash
just demo-reset                 # → ~/scratch/floop-demo, git repo with a baseline commit on main
FORCE=1 just demo-reset         # replace an existing copy (deletes its worktrees and branches)
```

Needs a JDK 25 and Maven (`mvn -B -q test` must pass clean).
