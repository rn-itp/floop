# Flows for working on floop

Flows that work on floop itself. They do not ship with floop. A floop contributor adds this
folder to `flow_paths` in `~/.floop/config.toml`, next to `flows/examples`:

```toml
flow_paths = ["~/Repos/floop/flows/examples", "~/Repos/floop/flows/dev"]
```

- `floop_dev` (`floop run floop-dev --issue N`): from a floop GitHub issue to a draft PR. It needs
  `gh` and `git` in `host_tools`; `vplan` there is optional (the rendered plan page).

`just setup-dev` checks all of this and prints a fix for each gap. It never writes the config.
