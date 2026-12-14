# Flows for working on floop

Flows that work on floop itself. They do not ship with floop. A floop contributor adds this
folder to `flow_paths` in `~/.floop/config.toml`, next to `flows/examples`:

```toml
flow_paths = ["~/Repos/floop/flows/examples", "~/Repos/floop/flows/dev"]
```

- `floop_dev` (`floop run floop-dev --issue N`): from a floop GitHub issue to a draft PR. It needs
  `gh` and `git` in `host_tools`; `vplan` there is optional (the rendered plan page).

`just setup-dev` checks all of this and prints a fix for each gap. It never writes the config.

On approve, `floop-dev` fetches `origin/<base>` and squashes the branch into one commit on top of
it. The reviewer and the human check diff against the merge base with `origin/<base>`, so a merge
of a newer `main` is not part of the change. If the change conflicts with `origin/<base>`, the run
goes back to the implementer (note: run `git merge origin/<base>` and fix the files), then through
review and the human check again.
