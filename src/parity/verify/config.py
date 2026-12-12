"""Optional per-folder settings for a legacy project: `parity.toml` next to `schema.sql`.

Everything here is declared by a person, not inferred, and every relaxation it makes is
printed in the report next to the diff it affected:

    stateful_outputs = true          # output tables start with seeded rows (their prior state)

    [parameters."Integration.GetLineageKey"]
    TableName = ["City", "Sale"]     # each seed set picks one, by a hash of its label

    [compare."integration.lineage"]
    key = ["Table Name"]             # match rows on these columns instead of the primary key
    ignore = ["Lineage Key"]         # not compared (e.g. keys drawn from a sequence)
    presence_only = ["Data Load Completed"]   # compared only as NULL / not NULL (clock values)

    seed_never_null = ["integration.city_staging"]   # seeds never put NULLs in these tables

    [seed_unique]                    # seeded values are unique in these columns
    "integration.movement_staging" = ["WWI Stock Item Transaction ID"]

    [seed_unique_together]           # seeded rows are unique on each column group
    "dimension.city" = [["WWI City ID", "Valid From"]]

    [[seed_rows]]                    # every non-empty seed set holds at least one such row
    table = "integration.lineage"
    values = { "Table Name" = "City" }
    nulls = ["Data Load Completed"]
"""

from __future__ import annotations

import tomllib
import zlib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

CONFIG_FILE = "parity.toml"


class TableRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: list[str] | None = None
    ignore: list[str] = []
    presence_only: list[str] = []

    def describe(self) -> list[str]:
        notes = []
        if self.ignore:
            notes.append(f"not compared (declared): {', '.join(self.ignore)}")
        if self.presence_only:
            notes.append(f"compared as NULL / not NULL only (declared): "
                         f"{', '.join(self.presence_only)}")  # fmt: skip
        if self.key is not None:
            notes.append(f"declared match key: {', '.join(self.key)}")
        return notes


class SeedRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    table: str
    values: dict[str, Any] = {}
    nulls: list[str] = []

    def describe(self) -> str:
        parts = [f"{k} = {v!r}" for k, v in self.values.items()]
        parts += [f"{c} IS NULL" for c in self.nulls]
        return f"{self.table}: a row with {', '.join(parts)}"


class LegacyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stateful_outputs: bool = False
    parameters: dict[str, dict[str, list[Any]]] = {}
    compare: dict[str, TableRules] = {}
    seed_rows: list[SeedRow] = Field(default_factory=list)
    seed_never_null: list[str] = []
    seed_unique: dict[str, list[str]] = {}
    seed_unique_together: dict[str, list[list[str]]] = {}

    def describe(self) -> list[str]:
        """The declarations that shape seeds and inputs, for the report."""
        notes = []
        if self.stateful_outputs:
            notes.append("output tables start from seeded rows (their state before the run)")
        notes += [f"seed sets always include {r.describe()}" for r in self.seed_rows]
        if self.seed_never_null:
            notes.append(f"seeds never put NULLs in: {', '.join(self.seed_never_null)}")
        for table, cols in sorted(self.seed_unique.items()):
            notes.append(f"seeded values are unique in {table}: {', '.join(cols)}")
        for table, groups in sorted(self.seed_unique_together.items()):
            for g in groups:
                notes.append(f"seeded rows are unique in {table} on ({', '.join(g)}) together")
        for proc, params in sorted(self.parameters.items()):
            given = ", ".join(f"@{k} in {v!r}" for k, v in params.items())
            notes.append(f"{proc} parameters (one choice per seed set): {given}")
        return notes

    def table_rules(self, table: str) -> TableRules | None:
        return self.compare.get(table.lower())

    def parameter_values(self, procedure: str, seed_label: str) -> dict[str, Any]:
        """Parameter values for one seed set: the same label always picks the same values,
        whatever list of seed sets it appears in."""
        given = self.parameters.get(procedure, {})
        pick = zlib.crc32(seed_label.encode())
        return {name: values[pick % len(values)] for name, values in given.items() if values}

    def dbt_vars(self, seed_label: str) -> dict[str, Any]:
        """Every procedure's parameters for one seed set, as dbt vars named after the
        parameter. Two procedures may not give one name different values."""
        out: dict[str, Any] = {}
        for procedure in sorted(self.parameters):
            for name, value in self.parameter_values(procedure, seed_label).items():
                if name in out and out[name] != value:
                    raise ValueError(f"parameter {name} has different values across procedures")
                out[name] = value
        return out


def load_config(root: Path) -> LegacyConfig:
    path = Path(root) / CONFIG_FILE
    if not path.is_file():
        return LegacyConfig()
    data = tomllib.loads(path.read_text())
    compare = {k.lower(): v for k, v in data.get("compare", {}).items()}
    seed_rows = [{**r, "table": r["table"].lower()} for r in data.get("seed_rows", [])]
    never_null = [n.lower() for n in data.get("seed_never_null", [])]
    unique = {k.lower(): v for k, v in data.get("seed_unique", {}).items()}
    together = {k.lower(): v for k, v in data.get("seed_unique_together", {}).items()}
    return LegacyConfig.model_validate(
        {
            **data,
            "compare": compare,
            "seed_rows": seed_rows,
            "seed_never_null": never_null,
            "seed_unique": unique,
            "seed_unique_together": together,
        }  # fmt: skip
    )
