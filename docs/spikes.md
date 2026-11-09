# flow-factory: spikes (milestone 0)

Unknowns to settle before code depends on them. Scripts go in `spikes/`. For each, record the exact
command, the relevant output, and the conclusion. Fill in the Claude Code and sbx versions used.

Claude Code version: _  ·  sbx version: _  ·  OS: _

| # | Question | Result | Conclusion / design impact |
|---|---|---|---|
| 1 | `claude -p --output-format stream-json`: which event carries the session id, and how early? | | |
| 2 | Structured output: is there a `--json-schema` flag (or equivalent) and how does it fail? | | |
| 3 | Does `--resume <id>` keep the session id or fork a new one? | | |
| 4 | Does `claude -p "/compact" --resume <id>` work headless? What id comes back? Token usage after? | | |
| 5 | Where is the context size / token usage in the output (for `compact=auto`)? | | |
| 6 | `--setting-sources`: can the user's `~/.claude` (CLAUDE.md, hooks, plugins, skills) be fully excluded? | | |
| 7 | `--mcp-config` + `--strict-mcp-config`: only the listed servers load? | | |
| 8 | Skills per call: does a plugin dir flag exist (`--plugin-dir`?) or is copying into `.claude/skills` the only way? | | |
| 9 | `--allowedTools` / `--disallowedTools` with `Bash(cmd:*)` patterns in `-p` mode: are denials enforced and reported? | | |
| 10 | sbx: is the Claude login shared by all sandboxes, or one `/login` per sandbox? | | |
| 11 | sbx: read-only mounts possible? | | |
| 12 | sbx: `sbx exec` with a cwd, env vars, stdin; are exit codes passed through? Startup time of a stopped sandbox? | | |
| 13 | sbx: does it run on Linux / WSL? If not, the `docker` executor is needed for WSL. | | |
| 14 | sbx: same absolute path inside the sandbox as on the host? | | |
| 15 | LangGraph `draw_ascii()` (grandalf) on a graph with a cycle: readable? | | |
| 16 | LangGraph: resuming after `kill -9` mid-node with `SqliteSaver`: does the node rerun cleanly? | | |
| 17 | LangGraph `interrupt()` + `Command(resume=…)` from a separate process later: works with `SqliteSaver`? | | |
