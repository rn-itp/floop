# Setting up floop

For someone who knows git, a terminal and Claude Code. This guide describes what exists today; the
reasoning is in [`design.md`](design.md) (the source of truth). Next: [`usage.md`](usage.md).
The same visually, with a checklist and an annotated config: [`explainers/setup.html`](explainers/setup.html).

## Prerequisites

- macOS or Linux/WSL. sbx on WSL is not confirmed yet (see issue #14, a docker executor).
- `git`, [`uv`](https://docs.astral.sh/uv/) and [`just`](https://just.systems/).
- Claude Code, logged in on a subscription (`claude` works in your terminal).
- Docker Sandboxes (`sbx`), where agents, tests and git run (design §8).

## Install the CLI

```bash
git clone <this repo> && cd floop
just setup                       # checks tools and logins, runs uv sync, checks the config
uv tool install --editable .     # puts `floop` on your PATH
```

`just setup` is the first step after cloning, and you can run it again at any time; it changes
nothing that is already set up. It checks the tools and logins above (for each one missing it
prints the fix), runs `uv sync` (Python 3.12 and the pinned dependencies), and checks
`~/.floop/config.toml` with floop's own loader. It never writes that file: when the file is
missing it prints [`setup-agent.md`](setup-agent.md), a guide for you or your coding agent to make
it with you, and stops. With a valid file it runs `floop list` and a short toy run (see "Check
that it works"). `FLOOP_SETUP_SKIP_SMOKE=1 just setup` skips that last part.

To work on floop itself with the `floop-dev` flow, run `just setup-dev` after it. It checks that
this repo is a trusted project (it holds `.floop/flows/floop_dev`), that `gh` and `git` are in `host_tools` (`vplan` is optional), the
sbx template of the floop repo, the `gh` login and the installed `floop`, and prints a fix for
each gap. Like `just setup`, it never writes the config and installs nothing.

An editable install follows the repo, so code changes apply at once. Reinstall after dependency
changes (`uv tool install --editable . --reinstall`). Without it, use `uv run floop …` from
the repo.

If you commit to floop, install the secret check once: `brew install gitleaks`, then `just hooks`
(a pre-commit hook that refuses a commit with a secret in it). `just secrets` scans the whole
history and the working tree.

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

There is one sandbox per (project, isolation profile), named `floop-<project>-<hash>-<profile>`:

```bash
sbx ls                           # the sandboxes
sbx rm floop-floop-demo-1a2b3c4d-workspace-readwrite   # start that one fresh; it is recreated on the next run
```

Only ever remove sandboxes whose name starts with `floop-`; others are not ours. The factory never
removes a sandbox itself.

## `~/.floop/config.toml`

The factory reads one file. `FLOOP_HOME` points it at another folder (the config is then
`$FLOOP_HOME/config.toml`), for a second setup or for experiments.

```toml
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

# Trusted tools a flow may run on this machine with your own logins (never project code).
# Flows that open PRs need these; check `gh auth status` and your acli login yourself.
host_tools = ["gh", "acli", "git"]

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
[project."~/scratch/floop-demo"]
template = "floop-java:latest"   # sbx image for this project's sandboxes
env = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }   # variables for every command of this project
```

Flows are not in the config: floop finds them by location. General flows (any repo) live in
`~/.floop/flows/<name>/`. Project flows live in `<project>/.floop/flows/<name>/`, committed with the
project; floop finds them from the project folder and from any folder below it (or from
`--dir`). The first time floop would import a project's flow code, it asks "Run flows from
`<project>`?" and stores the answer in `~/.floop/trusted.json`. `floop trust [path]` trusts a project
without a run. Without a terminal, floop fails and names `floop trust <path>`. The old list-of-folders key
in the config is an error. A project that holds a `.floop/` needs an sbx profile.

Every key:

| Key | Meaning |
| --- | --- |
| `min_executor` | Floor for isolation (`local` or `sbx`, default `local`). |
| `command_timeout_min` | Default timeout for executor commands, in minutes (default 10). |
| `compact_above_tokens`, `compact_before_gate_above_tokens` | Compaction thresholds (design §7). |
| `host_tools` | Bare names of trusted tools a flow may run on the host with your logins (default none), e.g. `["gh", "acli", "git"]` for flows that open PRs. Check `gh auth status` and your `acli` login yourself. |
| `allow_any_shell_on_local` | Allow `Bash` for any profile on `local` (default false). |
| `model_override` | One model for every agent call (tests use `haiku`). |
| `opener` | Program that opens the page `graph --open` writes. |
| `[isolation.<name>]` | `executor` (`sbx` or `local`) and `mount` (`readwrite` or `readonly`). |
| `[project."<path>"]` | `template` (sbx image), `env` (variables for the project's commands), `mounts_readonly`, `add_dirs` and `hidden` (see "A folder of repos"). |

`env` never holds secrets: it is plain text in a file, and every command of the project sees it
(`FLOOP_*` names are refused, they are the factory's). Secrets for project commands are not properly
handled yet.

Security settings (`min_executor`, `host_tools`, the isolation profiles, `allow_any_shell_on_local`, the
templates and `env`) only ever come from this file, never from a repo or a flow. A flow names an
isolation profile; this file decides what it means.

## A folder of repos (Acme)

A parent folder that holds several repos (and is not a repo itself) is set up as one project per
repo, plus a read-only project for the parent. A writing agent works in one repo, in that repo's
own sandbox; a read-write sandbox on the parent is refused. The parent only gets a read-only
sandbox, for agents that read across repos (planner, cross-reviewer).

```toml
[project."~/Repos/WorkRepos/Acme/acme-lib"]
template = "floop-java:latest"
mounts_readonly = ["~/.m2/repository", "~/Repos/WorkRepos/Acme/CLAUDE.md", "~/Repos/WorkRepos/Acme/.claude"]
add_dirs = ["~/Repos/WorkRepos/Acme"]
env = { MAVEN_ARGS = "-Dmaven.repo.local.tail=/Users/you/.m2/repository" }

[project."~/Repos/WorkRepos/Acme/acme-bff"]
template = "floop-java:latest"
mounts_readonly = ["~/.m2/repository", "~/Repos/WorkRepos/Acme/CLAUDE.md", "~/Repos/WorkRepos/Acme/.claude", "~/Repos/WorkRepos/Acme/acme-lib"]
add_dirs = ["~/Repos/WorkRepos/Acme"]
env = { MAVEN_ARGS = "-Dmaven.repo.local.tail=/Users/you/.m2/repository" }

[project."~/Repos/WorkRepos/Acme"]    # the parent: read-only profiles only
template = "floop-java:latest"
add_dirs = ["~/Repos/WorkRepos/Acme"]
```

- `mounts_readonly`: paths outside the repo, mounted read-only at the same path (files or
  folders; they must exist). Here: Maven's local repository, the parent's `CLAUDE.md` and
  `.claude`, and for `acme-bff` the `acme-lib` repo it builds against.
- `add_dirs`: folders every agent call of the project gets as `--add-dir`; the parent's
  `.claude/skills` load only that way. An entry must be the project, a folder above it, or
  contain a `mounts_readonly` path.
- `hidden`: exact paths (relative to the repo, or absolute inside a `mounts_readonly` path) that
  the agent sees empty and cannot write, e.g. `hidden = [".env"]`. They must exist; no globs. Not
  allowed on the `local` executor.
- Maven's tail repository (`-Dmaven.repo.local.tail=<path>`) lets a sandbox read the host's
  `~/.m2/repository` and write new artifacts into its own repository. Fill `~/.m2` on the host
  first (for example with `mvn dependency:go-offline`); the sandbox never needs registry credentials.
- Changing `mounts_readonly` or `hidden` gives the project a fresh sandbox. The old one goes
  when the runs that used it are deleted (`floop delete --sandboxes` removes only sandboxes no
  run uses). `add_dirs` is an argument of each call and changes nothing.

## Templates

A project without a `template` uses the stock sbx image (Python and uv). `template = "..."` takes
any sbx image name. For Java projects build the Java image once (JDK 25, Maven) and name it in
the project's table:

```bash
just sbx-template java           # builds floop-java:latest
just sbx-template java-node floop-acme:latest   # JDK 25, Maven and Node 24, under its own tag
```

`java-node` adds the latest Node.js 24 (official build, checksum checked) for projects whose
checks need Node (for example an API spec check). A project whose `.npmrc` points at a registry
the sandbox cannot reach sets `npm_config_registry = "https://registry.npmjs.org/"` in its
`env`.

For another stack, write your own script. `custom` runs it as root in the stock image (Debian)
and saves the result under your tag:

```bash
cat > ~/floop-go.sh <<'EOF'
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends golang-go
EOF
just sbx-template custom ~/floop-go.sh floop-go:latest
```

Then `template = "floop-go:latest"` in the project's table. Rebuild to update it.

A Python project that you also run from the host sets `UV_PROJECT_ENVIRONMENT`, so the sandbox
and the host do not share one `.venv`:

```toml
[project."~/code/my-python-project"]
env = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }
```

Add `.venv-sbx/` to that project's `.gitignore`.

## Check that it works

```bash
floop list                # the flows, what they do and their arguments
```

`just setup` runs `floop list` too, then the `toy` flow when it is a general flow (link this
repo's `flows/examples/toy` into `~/.floop/flows/`): one counting step and a gate, without an LLM or a sandbox. It deletes that run
at once.

Then the demo: a small Java project, copied to its own git repo.

```bash
just demo-reset                  # ~/scratch/floop-demo, a git repo with a baseline commit on main
```

The demo needs the `[project."~/scratch/floop-demo"]` table above and `just sbx-template java`. Write
a small `plan.mdx` (see [`usage.md`](usage.md)) and run:

```bash
floop run implement-review --project ~/scratch/floop-demo \
  --plan ~/scratch/plan.mdx --key LIB-1 --test-cmd "mvn -B -q test"
```

It ends at a gate that waits for you. `FORCE=1 just demo-reset` throws the copy away and starts
again.

## Where things are stored

```
~/.floop/
  config.toml
  factory.db           # runs, steps, agent calls and checkpoints (SQLite)
  runs/<run-id>/       # one folder per run: calls/ (transcripts), artifacts/
  sandboxes/           # empty workspaces of read-only sandboxes
```

Your projects only get a `.worktrees/<run-id>/` folder per run, which is excluded from git.
