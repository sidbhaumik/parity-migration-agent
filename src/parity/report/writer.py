"""Write and read the report files: migration.json (the record) and migration_report.md."""

from __future__ import annotations

from pathlib import Path

from parity.models import RunReport
from parity.report.markdown import render_markdown

JSON_FILE = "migration.json"
MARKDOWN_FILE = "migration_report.md"


def write_reports(report: RunReport, out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    json_path = out_dir / JSON_FILE
    md_path = out_dir / MARKDOWN_FILE
    json_path.write_text(report.model_dump_json(indent=2))
    md_path.write_text(render_markdown(report))
    return json_path, md_path


def load_report(path: Path) -> RunReport:
    return RunReport.model_validate_json(Path(path).read_text())


def render_file(json_path: Path, md_path: Path | None = None) -> Path:
    """Rebuild the markdown from a migration.json (no API calls)."""
    report = load_report(json_path)
    target = Path(md_path) if md_path else Path(json_path).with_name(MARKDOWN_FILE)
    target.write_text(render_markdown(report))
    return target
