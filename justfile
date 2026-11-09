# ABOUTME: Commands for working on flow-factory.
# ABOUTME: Run `just` to list them.

# List the commands
default:
    @just --list

# Create a scratch git repo from demo/ for flows to target (FORCE=1 to replace an existing one)
demo-reset target="~/scratch/ff-demo":
    scripts/demo_reset.sh {{target}}
