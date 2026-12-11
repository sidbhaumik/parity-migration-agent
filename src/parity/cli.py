"""Command-line interface for Parity."""

import typer

from parity import __version__

app = typer.Typer(help="Migrate legacy T-SQL stored procedures to dbt, verified by data diff.")


@app.callback()
def main() -> None:
    """Parity command-line interface."""


@app.command()
def version() -> None:
    """Print the Parity version."""
    typer.echo(__version__)
