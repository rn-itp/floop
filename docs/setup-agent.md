# Make the floop config together with the user

For a coding agent (or a person) that writes `config.toml` with the user. `just setup` prints this
page when the file is missing. `just setup` never writes the file: security settings come only
from it, never from a repo.

## Where the file goes

- `~/.floop/config.toml`. When `FLOOP_HOME` is set: `$FLOOP_HOME/config.toml`.
- Every key is in [`setup.md`](setup.md), section "`~/.floop/config.toml`". Use only those keys;
  floop refuses unknown keys in `[isolation.*]` and `[project."<path>"]`.

## Ask the user

1. Which projects will floop work on? Get the absolute path of each (`~/...` is fine). One
   `[project."<path>"]` table per project that needs settings.
2. The stack of each project:
   - Python and uv only: no `template` (the stock sbx image has them). If the user also runs
     the project from the host, set `env = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }`.
   - Java: `template = "floop-java:latest"` (build it with `just sbx-template java`).
   - Other: an own template, see `setup.md` "Templates".
   - Variables every command of the project needs go in `env`.
3. Which flows? floop finds them by location, not in the config: general flows in
   `~/.floop/flows/<name>/`, project flows in `<project>/.floop/flows/<name>/`. Example flows are in
   this repo's `flows/examples/` folder: link one into `~/.floop/flows/`. A floop contributor runs
   `floop trust <this repo>` (floop's own flows are in `.floop/flows/`).
4. Which trusted tools may flows run on the host with the user's logins? Flows that open PRs need
   `host_tools = ["gh", "git"]`, plus `"acli"` for Jira. Ask; the default is none.
5. Does a project need files outside its repo (a Maven cache, a parent `CLAUDE.md`)? Put them in
   `mounts_readonly`, never mounts that write.

## Safe defaults, and why

- `min_executor = "sbx"`: agents, tests and git run in a sandbox, never on this machine.
- Both isolation profiles use sbx:

  ```toml
  [isolation.workspace-readwrite]
  executor = "sbx"

  [isolation.workspace-readonly]
  executor = "sbx"
  mount = "readonly"
  ```

- Leave out `allow_any_shell_on_local` (default false): it lets an agent run any command on this
  machine.
- Leave out `model_override`: it is for tests, and replaces the model of every agent call.

## Never

- Never put secrets or tokens in the file. It is plain text, and every command of a project sees
  its `env`. Agents log in to sbx with the global `anthropic` secret (`sbx secret set anthropic`).
- Never copy settings from a repo or a flow into the file without the user's consent.

## Check

Run `just setup` again. It loads the file with floop's own checks and reports each error.
