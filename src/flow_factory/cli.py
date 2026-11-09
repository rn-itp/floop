# ABOUTME: The flow-factory command line: run, status, show, respond, resume and graph.
# ABOUTME: Each command runs in the foreground and exits; all state lives in the factory home.
import typer

from flow_factory.config import Config, ConfigError, factory_home, load_config

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _config() -> Config:
    try:
        return load_config(factory_home())
    except ConfigError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc


def _not_implemented() -> None:
    typer.echo("not implemented", err=True)
    raise typer.Exit(1)


@app.command()
def run() -> None:
    """Start a run of a flow."""
    _not_implemented()


@app.command()
def status() -> None:
    """List all runs and their status."""
    _config()
    _not_implemented()


@app.command()
def show() -> None:
    """Show the steps, gate and artifacts of one run."""
    _not_implemented()


@app.command()
def respond() -> None:
    """Answer the gate a run is waiting on, then continue it."""
    _not_implemented()


@app.command()
def resume() -> None:
    """Continue a dead or failed run from its last checkpoint."""
    _not_implemented()


@app.command()
def graph() -> None:
    """Print a flow's graph."""
    _not_implemented()


def main() -> None:
    app()


if __name__ == "__main__":
    main()
