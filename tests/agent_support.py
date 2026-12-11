"""Test helpers for the agent tools without SQL Server or a model.

The reference dbt models match SQL Server row for row (Phase 3), so their DuckDB outputs stand
in for the legacy outputs here. Tests may read evals/reference; the agent never can.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from parity.analyze import ProcedureAnalysis
from parity.verify import LegacyOutputs, LegacyProject, SeedSet, TargetRunner, model_name
from tests.fixture_expected import REFERENCE_DIR

_REF = re.compile(r"ref\(\s*'([A-Za-z0-9_]+)'\s*\)")
_MODELS = REFERENCE_DIR / "models"


def reference_outputs(
    project: LegacyProject,
    seeds: Sequence[SeedSet],
    procedures: Sequence[ProcedureAnalysis],
    work_dir: Path,
) -> LegacyOutputs:
    runner = TargetRunner(REFERENCE_DIR, project.tables, work_dir)
    models = sorted({model_name(t) for a in procedures for t in a.outputs})
    out: LegacyOutputs = {}
    for seed in seeds:
        result = runner.run(seed, models)
        assert result.built, result.messages
        out[seed.label] = {
            a.name: {t: result.outputs[model_name(t)] for t in a.outputs}  # type: ignore[misc]
            for a in procedures
        }
    return out


def reference_files(model: str) -> dict[str, str]:
    """The reference .sql files `model` needs (itself and every model it refs), by path
    relative to models/."""
    by_name = {p.stem: p for p in _MODELS.rglob("*.sql")}
    files: dict[str, str] = {}
    todo = [model]
    while todo:
        name = todo.pop()
        path = by_name[name]
        rel = path.relative_to(_MODELS).as_posix()
        if rel in files:
            continue
        files[rel] = path.read_text()
        todo += _REF.findall(files[rel])
    return files
