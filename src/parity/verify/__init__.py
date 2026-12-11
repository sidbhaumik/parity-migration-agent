"""Verification harness (no LLM): run legacy and target on the same seeds, diff the outputs."""

from parity.verify.diff import CompareRules, TableData, diff_table
from parity.verify.legacy_runner import LegacyRunError, LegacyRunner
from parity.verify.mssql import MssqlSettings
from parity.verify.schema import Column, Table, duckdb_ddl, infer_references, parse_schema
from parity.verify.seeds import (
    SEED_SET_NAMES,
    SeedSet,
    SeedTable,
    generate_seed_sets,
    harvest_literals,
    load_sql_seed,
)
from parity.verify.target_runner import TargetResult, TargetRunner
from parity.verify.verifier import (
    LegacyOutputs,
    LegacyProject,
    VerificationResult,
    default_seed_sets,
    load_legacy_project,
    model_name,
    run_legacy,
    verification_seed_sets,
    verify_project,
)

__all__ = [
    "SEED_SET_NAMES",
    "Column",
    "CompareRules",
    "LegacyOutputs",
    "LegacyProject",
    "LegacyRunError",
    "LegacyRunner",
    "MssqlSettings",
    "SeedSet",
    "SeedTable",
    "Table",
    "TableData",
    "TargetResult",
    "TargetRunner",
    "VerificationResult",
    "default_seed_sets",
    "diff_table",
    "duckdb_ddl",
    "generate_seed_sets",
    "harvest_literals",
    "infer_references",
    "load_legacy_project",
    "load_sql_seed",
    "model_name",
    "parse_schema",
    "run_legacy",
    "verification_seed_sets",
    "verify_project",
]
