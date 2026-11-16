# Setting up flow-factory

For someone who knows git, a terminal and Claude Code. This guide describes what exists today; the
reasoning is in [`design.md`](design.md) (the source of truth). Next: [`usage.md`](usage.md).
The same visually, with a checklist and an annotated config: [`explainers/setup.html`](explainers/setup.html).

## Prerequisites

- macOS or Linux/WSL. sbx on WSL is not confirmed yet (see [`improvements.md`](improvements.md)).
- `git`, [`uv`](https://docs.astral.sh/uv/) and [`just`](https://just.systems/).
- Claude Code, logged in on a subscription (`claude` works in your terminal).
- Docker Sandboxes (`sbx`), where agents, tests and git run (design §8).

## Install the CLI

```bash
git clone <this repo> && cd flow-factory
uv sync                          # Python 3.12 and the pinned dependencies
uv tool install --editable .     # puts `flow-factory` on your PATH
```

An editable install follows the repo, so code changes apply at once. Reinstall after dependency
changes (`uv tool install --editable . --reinstall`). Without it, use `uv run flow-factory …` from
the repo.

## sbx

Every sandbox logs in with one global `anthropic` secret. Set it once and check it:

```bash
sbx secret set anthropic
sbx secret ls                    # a line "(global)  service  anthropic" must be there
```

Before a run uses a sandbox, `ensure_ready` checks that the secret exists, creates the sandbox if
it is missing, checks that it has the mounts the profile expects, and copies your host git
`user.name` and `user.email` into it (commits happen in the sandbox). Any failure stops the run
with a message that says what to do.

There is one sandbox per (project, isolation profile), named `ff-<project>-<hash>-<profile>`:

```bash
sbx ls                           # the sandboxes
sbx rm ff-ff-demo-1a2b3c4d-workspace-readwrite   # start that one fresh; it is recreated on the next run
```

Only ever remove sandboxes whose name starts with `ff-`; others are not ours. The factory never
removes a sandbox itself.

## `~/.flow-factory/config.toml`

The factory reads one file. `FLOW_FACTORY_HOME` points it at another folder (the config is then
`$FLOW_FACTORY_HOME/config.toml`), for a second setup or for experiments.

```toml
# Where flows live: absolute, with ~, or relative to the factory home.
flow_paths = ["~/flow-factory/flows"]

# The weakest executor an isolation profile may resolve to: "local" (this machine, no isolation)
# or "sbx". With "sbx", a profile that says "local" is refused.
min_executor = "sbx"

# Minutes a command run through an executor (tests, git) may take. Default 10.
command_timeout_min = 10

# Agent sessions are compacted when their context reaches this many tokens. Defaults 150000
# after a call, and 50000 before a human gate.
compact_above_tokens = 150000
compact_before_gate_above_tokens = 50000

# Let a profile allow every shell command on the local executor. Default false; for debugging.
allow_any_shell_on_local = false

# Use this model for every agent call instead of the profile's. For tests; leave it out.
# model_override = "haiku"

# The program `graph --open` opens its page with. Default: open (macOS), xdg-open (Linux),
# wslview (WSL).
# opener = "open"

# What a profile means. The shipped flows use these two names.
[isolation.workspace-readwrite]
executor = "sbx"                 # "sbx" or "local"

[isolation.workspace-readonly]
executor = "sbx"
mount = "readonly"               # "readwrite" (default) or "readonly"; readonly needs sbx

# Settings for one project, keyed by its absolute path (or ~/...).
[project."~/scratch/ff-demo"]
template = "flow-factory-java:latest"   # sbx image for this project's sandboxes
env = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }   # variables for every command of this project
```

Every key:

| Key | Meaning |
| --- | --- |
| `flow_paths` | Folders searched for flows. |
| `min_executor` | Floor for isolation (`local` or `sbx`, default `local`). |
| `command_timeout_min` | Default timeout for executor commands, in minutes (default 10). |
| `compact_above_tokens`, `compact_before_gate_above_tokens` | Compaction thresholds (design §7). |
| `allow_any_shell_on_local` | Allow `Bash` for any profile on `local` (default false). |
| `model_override` | One model for every agent call (tests use `haiku`). |
| `opener` | Program that opens the page `graph --open` writes. |
| `[isolation.<name>]` | `executor` (`sbx` or `local`) and `mount` (`readwrite` or `readonly`). |
| `[project."<path>"]` | `template` (sbx image) and `env` (variables for the project's commands). |

`env` never holds secrets: it is plain text in a file, and every command of the project sees it
(`FF_*` names are refused, they are the factory's). Secrets for project commands are not properly
handled yet.

Security settings (`min_executor`, the isolation profiles, `allow_any_shell_on_local`, the
templates and `env`) only ever come from this file, never from a repo or a flow. A flow names an
isolation profile; this file decides what it means.

## Templates

A project without a `[project."<path>"]` table uses the stock sbx image (Python and uv). For Java
projects build the Java image once (JDK 25, Maven) and name it in the project's table:

```bash
just sbx-template java           # builds flow-factory-java:latest
```

A Python project that you also run from the host sets `UV_PROJECT_ENVIRONMENT`, so the sandbox
and the host do not share one `.venv`:

```toml
[project."~/code/my-python-project"]
env = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }
```

Add `.venv-sbx/` to that project's `.gitignore`.

## Check that it works

```bash
flow-factory list                # the flows, what they do and their arguments
```

Then the demo: a small Java project, copied to its own git repo.

```bash
just demo-reset                  # ~/scratch/ff-demo, a git repo with a baseline commit on main
```

The demo needs the `[project."~/scratch/ff-demo"]` table above and `just sbx-template java`. Write
a small `plan.mdx` (see [`usage.md`](usage.md)) and run:

```bash
flow-factory run implement-review --project ~/scratch/ff-demo \
  --plan ~/scratch/plan.mdx --key LIB-1 --test-cmd "mvn -B -q test"
```

It ends at a gate that waits for you. `FORCE=1 just demo-reset` throws the copy away and starts
again.

## Where things are stored

```
~/.flow-factory/
  config.toml
  factory.db           # runs, steps, agent calls and checkpoints (SQLite)
  runs/<run-id>/       # one folder per run: calls/ (transcripts), artifacts/
  sandboxes/           # empty workspaces of read-only sandboxes
```

Your projects only get a `.worktrees/<run-id>/` folder per run, which is excluded from git.
