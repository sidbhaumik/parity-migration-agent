"""Command-line interface for Parity."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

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


@app.command()
def migrate(
    legacy_dir: Annotated[Path, typer.Argument(help="Folder with schema.sql and procedures/.")],
    out: Annotated[Path, typer.Option("--out", help="Output dbt project folder.")],
    max_attempts: Annotated[
        int, typer.Option(min=1, help="run_verification attempts per agent session.")
    ] = 3,
    max_budget_usd: Annotated[
        float | None, typer.Option(min=0.0, help="Stop starting agent sessions past this cost.")
    ] = None,
    routing: Annotated[
        str,
        typer.Option(
            help="auto: Opus 5.5 at medium for procedures with no hard constructs, high for "
            "the rest, escalating to high on failure. fixed: --model and --effort for all."
        ),
    ] = "auto",
    escalate: Annotated[
        bool, typer.Option(help="auto routing: retry a failed procedure one tier up.")
    ] = True,
    model: Annotated[str, typer.Option(help="fixed routing: Claude model id.")] = (
        "claude-opus-5-5"
    ),
    effort: Annotated[
        str, typer.Option(help="fixed routing: low, medium, high, xhigh or max.")
    ] = "high",
    max_turns: Annotated[int, typer.Option(min=1, help="Agent turns per procedure.")] = 80,
    only: Annotated[
        list[str] | None,
        typer.Option(help="Migrate only these procedures (name or file prefix such as 01)."),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose", "-v", help="Show each model write, dbt build and verification attempt."
        ),
    ] = False,
) -> None:
    """Migrate every procedure in LEGACY_DIR and verify each against SQL Server."""
    from parity.migrate import MigrateConfig
    from parity.migrate import migrate as run_migrate
    from parity.verify.mssql import MssqlUnavailable

    if routing not in {"auto", "fixed"}:
        raise typer.BadParameter("routing must be auto or fixed")
    if effort not in {"low", "medium", "high", "xhigh", "max"}:
        raise typer.BadParameter("effort must be low, medium, high, xhigh or max")
    if not (legacy_dir / "schema.sql").is_file():
        raise typer.BadParameter(f"{legacy_dir} has no schema.sql")
    cfg = MigrateConfig(
        legacy_dir=legacy_dir,
        out_dir=out,
        max_attempts=max_attempts,
        max_budget_usd=max_budget_usd,
        routing=routing,  # type: ignore[arg-type]
        escalate=escalate,
        model=model,
        effort=effort,  # type: ignore[arg-type]
        max_turns=max_turns,
        only=tuple(only or ()),
        verbose=verbose,
    )
    try:
        report = asyncio.run(run_migrate(cfg, log=lambda m: typer.echo(m, err=True)))
    except (FileExistsError, ValueError, MssqlUnavailable) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None
    for p in report.procedures:
        m = p.migration
        tiers = " -> ".join(s.effort for s in p.sessions) or "-"
        typer.echo(
            f"{m.status:<12} {m.procedure:<40} effort={tiers} attempts={m.attempts} "
            f"cost=${p.cost_usd:.2f} turns={p.turns} time={p.duration_s:.0f}s"
        )
    counts = report.counts()
    typer.echo(
        f"\n{counts['VERIFIED']} VERIFIED, {counts['MISMATCH']} MISMATCH, "
        f"{counts['NEEDS_HUMAN']} NEEDS_HUMAN. Total cost ${report.total_cost_usd:.2f}, "
        f"wall time {report.wall_seconds:.0f}s. Reports: {out / 'migration_report.md'}, "
        f"{out / 'migration.json'}"
    )


@app.command()
def render(
    report_json: Annotated[Path, typer.Argument(help="A migration.json from parity migrate.")],
    out: Annotated[
        Path | None, typer.Option("--out", help="Markdown file (default: next to the JSON).")
    ] = None,
) -> None:
    """Rebuild migration_report.md from migration.json. No API calls."""
    from pydantic import ValidationError

    from parity.report import render_file

    if not report_json.is_file():
        raise typer.BadParameter(f"{report_json} does not exist")
    try:
        target = render_file(report_json, out)
    except (ValidationError, ValueError) as exc:
        typer.echo(f"error: {report_json} is not a valid migration.json: {exc}", err=True)
        raise typer.Exit(2) from None
    typer.echo(str(target))


@app.command()
def triage(
    legacy_dir: Annotated[Path, typer.Argument(help="Folder with procedures/*.sql.")],
    out: Annotated[
        Path | None, typer.Option("--out", help="Write the Markdown table to this file.")
    ] = None,
) -> None:
    """Sort procedures into in scope and out of scope. No model calls, no database."""
    from parity.analyze import analyze_directory
    from parity.triage import render, summary
    from parity.triage import triage as run_triage

    if not (legacy_dir / "procedures").is_dir():
        raise typer.BadParameter(f"{legacy_dir}/procedures does not exist")
    rows = run_triage(analyze_directory(legacy_dir))
    for verdict, n in summary(rows).most_common():
        typer.echo(f"{n:4}  {verdict}")
    if out is not None:
        out.write_text(render(rows, legacy_dir.name))
        typer.echo(str(out))


@app.command()
def verify(
    project_dir: Annotated[
        Path, typer.Argument(help="Folder with models/ (a parity migrate run or your own).")
    ],
    legacy_dir: Annotated[
        Path, typer.Option("--legacy", help="Folder with schema.sql and procedures/.")
    ] = Path("fixtures/legacy"),
    fail_on: Annotated[
        str, typer.Option(help="Statuses that fail: mismatch, needs_human (comma list).")
    ] = "mismatch",
    seeds: Annotated[str, typer.Option(help="Seed numbers for the generated sets.")] = "0,1",
    only: Annotated[
        list[str] | None, typer.Option(help="Verify only these procedures (name or prefix).")
    ] = None,
    quick: Annotated[
        bool, typer.Option(help="Smoke test on 3 seed sets instead of all of them.")
    ] = False,
    out: Annotated[
        Path | None, typer.Option("--out", help="Report folder (default: PROJECT_DIR).")
    ] = None,
) -> None:
    """Re-verify a models folder against the legacy procedures. No model calls.

    Exit 0 when nothing fails, 1 when a procedure's status is in --fail-on, 2 on bad input or
    when SQL Server is unreachable."""
    from parity.verify.mssql import MssqlUnavailable
    from parity.verify_run import parse_fail_on, verify_models, write_verify_reports

    try:
        fail = parse_fail_on(fail_on)
        seed_numbers = [int(s) for s in seeds.split(",") if s.strip()]
        report = verify_models(project_dir, legacy_dir, seeds=seed_numbers, only=only or [],
                               quick=quick, log=lambda m: typer.echo(m, err=True))  # fmt: skip
    except (ValueError, FileNotFoundError, MssqlUnavailable) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None
    j, m = write_verify_reports(report, out or project_dir)
    c = report.counts()
    typer.echo(
        f"{c['VERIFIED']} VERIFIED, {c['MISMATCH']} MISMATCH, {c['NEEDS_HUMAN']} NEEDS_HUMAN, "
        f"{len(report.no_models)} without models. Reports: {m}, {j}"
    )
    failed = report.failed(fail)
    if failed:
        typer.echo(f"FAILED ({', '.join(sorted(fail))}): {', '.join(failed)}", err=True)
        raise typer.Exit(1)


@app.command()
def mcp(
    legacy: Annotated[
        list[Path],
        typer.Option("--legacy", help="Legacy folder callers may use, by its folder name."),
    ],
    root: Annotated[
        list[Path], typer.Option("--root", help="Folder that model folders must be under.")
    ],
) -> None:
    """Serve triage and verify to other agents over MCP (stdio). No migrate tool.

    Needs the extra: uv sync --extra mcp."""
    from parity.mcp_server import ParityTools, ServerConfig, build_server

    try:
        config = ServerConfig.build(legacy, root)
        server = build_server(ParityTools(config))
    except (ValueError, ImportError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None
    server.run()


@app.command("verify-target")
def verify_target(
    target: Annotated[str, typer.Argument(help="Target engine. Only 'databricks' for now.")],
    run_dir: Annotated[Path, typer.Argument(help="A finished `parity migrate` output folder.")],
    profile: Annotated[
        str, typer.Option(help="Databricks CLI profile to use. Required; never guessed.")
    ],
    warehouse: Annotated[str, typer.Option(help="SQL warehouse id (databricks warehouses list).")],
    catalog: Annotated[
        str, typer.Option(help="Catalog for the scratch schemas (created and dropped per run).")
    ],
    legacy_dir: Annotated[
        Path, typer.Option("--legacy", help="Folder with schema.sql and procedures/.")
    ] = Path("fixtures/legacy"),
    quick: Annotated[
        bool, typer.Option(help="Smoke test on 3 seed sets instead of all of them.")
    ] = False,
) -> None:
    """Re-verify a run's DuckDB-verified models on Databricks. No model calls.

    Models are translated with sqlglot, guarded, built with dbt-databricks in scratch schemas
    and diffed against SQL Server. The scratch schemas are dropped at the end."""
    from parity.verify.mssql import MssqlUnavailable

    if target != "databricks":
        raise typer.BadParameter("only 'databricks' is supported")
    if not (run_dir / "migration.json").is_file():
        raise typer.BadParameter(f"{run_dir} has no migration.json")
    try:
        from parity.verify.databricks import DatabricksSettings, DatabricksUnavailable
        from parity.verify_target import verify_on_databricks, write_target_reports
    except ImportError as exc:
        typer.echo(f"error: {exc.name} is missing; run: uv sync --extra databricks", err=True)
        raise typer.Exit(2) from None
    try:
        settings = DatabricksSettings(profile=profile, warehouse_id=warehouse, catalog=catalog)
        report = verify_on_databricks(run_dir, legacy_dir, settings, quick=quick,
                                      log=lambda m: typer.echo(m, err=True))  # fmt: skip
    except (ValueError, MssqlUnavailable, DatabricksUnavailable) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None
    j, m = write_target_reports(report, run_dir)
    c = report.counts()
    typer.echo(f"{c['VERIFIED']} VERIFIED, {c['MISMATCH']} MISMATCH, {c['NEEDS_HUMAN']} "
               f"NEEDS_HUMAN, {c['NOT_PORTABLE']} NOT_PORTABLE on Databricks. "
               f"Reports: {m}, {j}")  # fmt: skip
    if report.schemas_left:
        typer.echo(f"WARNING: scratch schemas not dropped: {', '.join(report.schemas_left)}",
                   err=True)  # fmt: skip
        raise typer.Exit(1)
