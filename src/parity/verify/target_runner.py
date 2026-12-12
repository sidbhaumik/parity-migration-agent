"""Load a seed set into a fresh local DuckDB file, run the dbt project, read the outputs.

`dbt run` and `dbt test` are separate invocations, so a failing data test never stops the
models from being built and compared. Convention: the dbt model for legacy output table
`rpt.<name>` is named `<name>`. The project's profile must read its DuckDB path from the
`PARITY_DUCKDB_PATH` environment variable.
"""

from __future__ import annotations

import itertools
import json
import os
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from parity.verify.diff import TableData
from parity.verify.schema import Table, duckdb_ddl
from parity.verify.seeds import SeedSet

DUCKDB_PATH_ENV = "PARITY_DUCKDB_PATH"
_MODEL_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TEST_OK = {"pass", "warn"}
_DB_COUNTER = itertools.count()


@dataclass
class TargetResult:
    built: bool
    tests_passed: bool
    outputs: dict[str, TableData] = field(default_factory=dict)  # model name -> rows
    messages: list[str] = field(default_factory=list)
    failed_tests: dict[str, list[str]] = field(default_factory=dict)  # model -> failing tests


@contextmanager
def _env(name: str, value: str) -> Iterator[None]:
    previous = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


class TargetRunner:
    def __init__(self, project_dir: Path, tables: Mapping[str, Table], work_dir: Path) -> None:
        self.project_dir = Path(project_dir)
        self.tables = dict(tables)
        self.work_dir = Path(work_dir)

    def run(
        self, seed: SeedSet, models: Sequence[str], dbt_vars: Mapping[str, Any] | None = None
    ) -> TargetResult:
        """Build and test `models` on `seed`. `dbt_vars` carries procedure parameters."""
        for m in models:
            if not _MODEL_NAME.match(m):
                raise ValueError(f"invalid model name: {m!r}")
        self.work_dir.mkdir(parents=True, exist_ok=True)
        # Unique per process: dbt-duckdb keeps DuckDB instances open by path, so a reused
        # name would reopen the old database even after the file is deleted.
        db_path = self.work_dir / f"{seed.name}_{seed.seed}_{next(_DB_COUNTER)}.duckdb"
        self._load(db_path, seed)

        select = " ".join(f"+{m}" for m in models)
        messages: list[str] = []
        extra = ["--vars", json.dumps(dict(dbt_vars), default=str)] if dbt_vars else []
        with _env(DUCKDB_PATH_ENV, str(db_path)):
            run = self._dbt("run", select, extra)
            run_nodes = _results(run)
            ok_models = {
                n.node.name: n.node.relation_name
                for n in run_nodes
                if n.node.resource_type == "model" and str(n.status) == "success"
            }
            messages += [
                f"{n.node.name}: {n.status}: {n.message}"
                for n in run_nodes
                if str(n.status) != "success"
            ]
            if run.exception is not None:
                messages.append(f"dbt run: {type(run.exception).__name__}: {run.exception}")
            built = all(m in ok_models for m in models)
            if not built:
                messages += [f"{m}: not built" for m in models if m not in ok_models]
            tests_passed = False
            failed_tests: dict[str, list[str]] = {}
            if built:
                test = self._dbt("test", select, extra)
                test_nodes = _results(test)
                failing = [n for n in test_nodes if str(n.status) not in _TEST_OK]
                messages += [f"{n.node.name}: {n.status}" for n in failing]
                for n in failing:
                    for dep in n.node.depends_on.nodes:
                        if dep.startswith("model."):
                            failed_tests.setdefault(dep.split(".")[-1], []).append(n.node.name)
                tests_passed = test.exception is None and not failing

        outputs: dict[str, TableData] = {}
        with duckdb.connect(str(db_path)) as con:
            for m in models:
                if m in ok_models:
                    cur = con.execute(f"select * from {ok_models[m]}")
                    columns = tuple(d[0] for d in cur.description)
                    outputs[m] = TableData(columns=columns, rows=tuple(cur.fetchall()))
        return TargetResult(built, tests_passed, outputs, messages, failed_tests)

    def _load(self, db_path: Path, seed: SeedSet) -> None:
        with duckdb.connect(str(db_path)) as con:
            con.execute(duckdb_ddl(self.tables.values()))
            for name, data in seed.tables.items():
                if data.rows:
                    marks = ", ".join("?" for _ in data.columns)
                    cols = ", ".join(_quote(c) for c in data.columns)
                    table = ".".join(_quote(part) for part in name.split(".", 1))
                    con.executemany(
                        f"insert into {table} ({cols}) values ({marks})",
                        [list(r) for r in data.rows],
                    )

    def _dbt(self, command: str, select: str, extra: Sequence[str] = ()) -> Any:
        from dbt.cli.main import dbtRunner

        return dbtRunner().invoke(
            [
                command,
                *extra,
                "--select",
                select,
                "--project-dir",
                str(self.project_dir),
                "--profiles-dir",
                str(self.project_dir),
                "--target-path",
                str(self.work_dir / "target"),
                "--log-path",
                str(self.work_dir / "logs"),
                "--quiet",
            ]
        )


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _results(result: Any) -> list[Any]:
    inner = getattr(result, "result", None)
    return list(getattr(inner, "results", None) or [])
