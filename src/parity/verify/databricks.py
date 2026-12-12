"""Verify finished migrations on Databricks (Phase 9, verify-only).

No model is involved. A run's dbt models, already VERIFIED on DuckDB, are translated to
Databricks SQL with sqlglot, checked by a guard, and built with dbt-databricks in schemas
created for this run only. Their outputs are diffed against the legacy procedures' outputs
from SQL Server with the same rules and status logic as the DuckDB verifier. Every schema
the run created is dropped at the end, whatever happens.

Limits that keep this safe to run as a real user (docs/THREAT_MODEL.md):
- The Databricks profile is always named by the caller; nothing picks one.
- The token is short-lived, passed to dbt through an environment variable, never written to
  disk and scrubbed from every message.
- Ported SQL may read only its `ref`/`source` inputs and CTEs, may be a single query, and may
  not call functions that reach secrets, files, the network, models or the JVM.
- Sources point only at this run's scratch schemas.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from parity.verify.diff import TableData
from parity.verify.schema import Column, Table
from parity.verify.seeds import SeedSet
from parity.verify.target_runner import TargetResult

_NAME = re.compile(r"[A-Za-z0-9_]+")
_WAREHOUSE = re.compile(r"[0-9a-f]{8,32}")
_JINJA = re.compile(r"\{\{.*?\}\}", re.DOTALL)
_TOKEN = re.compile(r"__parity_j(\d+)__")
_CONFIG = re.compile(r"^\s*config\(")
PROFILE = "parity_databricks"
ENV_HOST, ENV_PATH, ENV_TOKEN = "PARITY_DBX_HOST", "PARITY_DBX_HTTP_PATH", "PARITY_DBX_TOKEN"

# Functions that reach outside the query: secrets, files, streams, the network, AI models,
# the JVM, or session state. Matched case-insensitively on the function name.
DENIED_FUNCTIONS = frozenset(
    {
        "secret",
        "try_secret",
        "read_files",
        "cloud_files",
        "read_kafka",
        "read_kinesis",
        "read_pubsub",
        "read_pulsar",
        "read_statestore",
        "read_state_metadata",
        "http_request",
        "java_method",
        "reflect",
        "try_reflect",
        "input_file_name",
        "input_file_block_start",
        "input_file_block_length",
        "current_user",
        "session_user",
        "user",
        "current_metastore",
        "is_member",
        "is_account_group_member",
        "vector_search",
        "remote_query",
        "sql_keyword",
    }
)
DENIED_PREFIXES = ("ai_", "h3_", "st_", "read_")


class PortError(ValueError):
    """A model that cannot be translated, or that the Databricks guard refuses."""


# --- translation ----------------------------------------------------------------------------


def port_model(sql: str) -> str:
    """Translate one dbt model from DuckDB to Databricks SQL, keeping its Jinja calls.

    `{{ ref(...) }}` and `{{ source(...) }}` become placeholder table names during the
    translation; `{{ config(...) }}` is set aside and put back on top."""
    configs: list[str] = []
    jinja: list[str] = []

    def hold(m: re.Match[str]) -> str:
        inner = m.group(0)[2:-2].strip()
        if _CONFIG.match(inner):
            configs.append(m.group(0))
            return ""
        jinja.append(m.group(0))
        return f"__parity_j{len(jinja) - 1}__"

    body = _JINJA.sub(hold, sql)
    try:
        trees = sqlglot.parse(body, read="duckdb")
    except sqlglot.errors.ParseError as exc:
        raise PortError(f"cannot parse: {str(exc).splitlines()[0][:200]}") from None
    trees = [t for t in trees if t is not None]
    if len(trees) != 1:
        raise PortError(f"a model must be one query, found {len(trees)} statements")
    tree = trees[0]
    check_databricks_query(tree, n_inputs=len(jinja))
    try:
        out = tree.sql(
            dialect="databricks", pretty=True, unsupported_level=sqlglot.ErrorLevel.RAISE
        )
    except sqlglot.errors.UnsupportedError as exc:
        raise PortError(f"no Databricks equivalent: {str(exc)[:200]}") from None
    for bad in ("INT128", "HUGEINT", "UHUGEINT"):
        if re.search(rf"\b{bad}\b", out):
            raise PortError(f"type {bad} has no Databricks equivalent")
    out = _TOKEN.sub(lambda m: jinja[int(m.group(1))], out)
    return "\n".join([*configs, out]) + "\n"


def check_databricks_query(tree: exp.Expression, n_inputs: int) -> None:
    """Allow one read-only query over its ref/source inputs and CTEs, with no functions that
    reach outside the query. Run on the placeholder form, before Jinja is put back."""
    if not isinstance(tree, exp.Query):
        raise PortError(f"a model must be a query, not {type(tree).__name__}")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for t in tree.find_all(exp.Table):
        name = t.name
        m = _TOKEN.fullmatch(name)
        if m and int(m.group(1)) < n_inputs and not (t.db or t.catalog):
            continue
        if name.lower() in ctes and not (t.db or t.catalog):
            continue
        raise PortError(f"table {t.sql()[:80]!r} is not a ref(), source() or CTE")
    for node in tree.walk():
        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name in DENIED_FUNCTIONS or name.startswith(DENIED_PREFIXES):
                raise PortError(f"function {name}() is not allowed on Databricks")
        if isinstance(node, exp.Command | exp.Set | exp.Use | exp.DDL | exp.DML):
            raise PortError(f"{type(node).__name__} statements are not allowed")


@dataclass
class PortResult:
    written: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)  # model path -> reason


def port_project(
    models_dir: Path,
    project_dir: Path,
    catalog: str,
    schemas: ScratchSchemas,
    input_tables: Sequence[Table],
) -> PortResult:
    """Write a dbt-databricks project for the models in `models_dir` into `project_dir`."""
    if project_dir.exists():
        shutil.rmtree(project_dir)
    out_models = project_dir / "models"
    out_models.mkdir(parents=True)
    result = PortResult()
    for src in sorted(models_dir.rglob("*")):
        rel = src.relative_to(models_dir).as_posix()
        if not src.is_file() or src.is_symlink() or rel == "sources.yml":
            continue
        dst = out_models / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix == ".yml":
            shutil.copyfile(src, dst)  # model properties and data tests; already guarded
        elif src.suffix == ".sql":
            try:
                dst.write_text(port_model(src.read_text()))
                result.written.append(rel)
            except PortError as exc:
                result.errors[rel] = str(exc)
    (out_models / "sources.yml").write_text(sources_yml(catalog, schemas, input_tables))
    (project_dir / "dbt_project.yml").write_text(DBT_PROJECT)
    (project_dir / "profiles.yml").write_text(profiles_yml(catalog, schemas.models))
    return result


DBT_PROJECT = f"""\
# Generated by parity verify-target databricks from DuckDB-verified models.
name: parity_migration
version: "0.1.0"
config-version: 2
profile: {PROFILE}
model-paths: ["models"]
macro-paths: []
seed-paths: []
snapshot-paths: []
analysis-paths: []
test-paths: []
flags:
  send_anonymous_usage_stats: false
models:
  parity_migration:
    staging:
      +materialized: view
    intermediate:
      +materialized: view
    marts:
      +materialized: table
"""


def profiles_yml(catalog: str, schema: str) -> str:
    _check_name(catalog, "catalog")
    _check_name(schema, "schema")
    return (
        f"# Credentials come from the environment for this process only.\n{PROFILE}:\n"
        "  target: scratch\n  outputs:\n    scratch:\n      type: databricks\n"
        f"      host: \"{{{{ env_var('{ENV_HOST}') }}}}\"\n"
        f"      http_path: \"{{{{ env_var('{ENV_PATH}') }}}}\"\n"
        f"      token: \"{{{{ env_var('{ENV_TOKEN}') }}}}\"\n"
        f"      catalog: {catalog}\n      schema: {schema}\n      threads: 4\n"
    )


def sources_yml(catalog: str, schemas: ScratchSchemas, tables: Sequence[Table]) -> str:
    from parity.tools.project import source_name

    lines = ["version: 2", "sources:"]
    by_schema: dict[str, list[Table]] = {}
    for t in tables:
        by_schema.setdefault(t.schema, []).append(t)
    for legacy_schema, members in by_schema.items():
        lines += [
            f"  - name: {source_name(legacy_schema)}",
            f"    database: {catalog}",
            f"    schema: {schemas.for_legacy(legacy_schema)}",
            "    tables:",
        ]
        lines += [f"      - name: {t.name}" for t in members]
    return "\n".join(lines) + "\n"


# --- connection and scratch schemas ---------------------------------------------------------


def _check_name(value: str, what: str) -> str:
    if not _NAME.fullmatch(value or ""):
        raise ValueError(f"{what} must be letters, digits or _")
    return value


@dataclass(frozen=True)
class DatabricksSettings:
    """What the caller chose. Nothing here is a secret."""

    profile: str
    warehouse_id: str
    catalog: str

    def __post_init__(self) -> None:
        if not self.profile:
            raise ValueError("a Databricks CLI profile is required (--profile)")
        if not _WAREHOUSE.fullmatch(self.warehouse_id or ""):
            raise ValueError("warehouse id must be the hex id from `databricks warehouses list`")
        _check_name(self.catalog, "catalog")


@dataclass(frozen=True)
class Connection:
    host: str  # hostname, no scheme
    http_path: str
    token: str = field(repr=False)

    def scrub(self, text: str) -> str:
        return text.replace(self.token, "<token>") if self.token else text


def connect_settings(settings: DatabricksSettings) -> Connection:
    """Resolve the profile to a host and a short-lived bearer token, via the Databricks SDK."""
    from databricks.sdk.core import Config

    try:
        cfg = Config(profile=settings.profile)
        header = cfg.authenticate().get("Authorization", "")
    except Exception as exc:  # noqa: BLE001 - SDK errors can carry config details
        raise DatabricksUnavailable(
            f"cannot authenticate with profile {settings.profile!r}: {type(exc).__name__} "
            f"(run: databricks auth login --profile {settings.profile})"
        ) from None
    if not header.startswith("Bearer "):
        raise DatabricksUnavailable("the profile did not yield a bearer token")
    host = (cfg.host or "").removeprefix("https://").rstrip("/")
    return Connection(
        host, f"/sql/1.0/warehouses/{settings.warehouse_id}", header.removeprefix("Bearer ")
    )


class DatabricksUnavailable(RuntimeError):
    """Databricks cannot be reached or authenticated. Messages never include the token."""


@dataclass(frozen=True)
class ScratchSchemas:
    prefix: str  # parity_<utc stamp>_<random>
    legacy_schemas: tuple[str, ...]

    @classmethod
    def new(cls, legacy_schemas: Sequence[str], now: datetime | None = None) -> ScratchSchemas:
        stamp = (now or datetime.now(UTC)).strftime("%Y%m%d%H%M%S")
        return cls(f"parity_{stamp}_{secrets.token_hex(3)}", tuple(sorted(set(legacy_schemas))))

    def for_legacy(self, schema: str) -> str:
        return _check_name(f"{self.prefix}_{schema}", "schema")

    @property
    def models(self) -> str:
        return f"{self.prefix}_models"

    @property
    def all(self) -> list[str]:
        return [*(self.for_legacy(s) for s in self.legacy_schemas), self.models]


class Warehouse:
    """A SQL connection used only by the harness: create and drop scratch schemas, load seeds,
    read model outputs. Never exposed to a model."""

    def __init__(self, conn: Connection, catalog: str, connect: Callable[..., Any] | None = None):
        self.conn = conn
        self.catalog = _check_name(catalog, "catalog")
        self._connect = connect
        self._db: Any = None
        self.created: list[str] = []

    def __enter__(self) -> Warehouse:
        if self._connect is None:
            from databricks import sql

            self._connect = sql.connect
        self._db = self._connect(
            server_hostname=self.conn.host,
            http_path=self.conn.http_path,
            access_token=self.conn.token,
        )
        return self

    def __exit__(self, *exc: object) -> None:
        if self._db is not None:
            self._db.close()

    def execute(self, sql: str) -> list[tuple[Any, ...]]:
        with self._db.cursor() as cur:
            cur.execute(sql)
            if cur.description is None:
                return []
            return [tuple(r) for r in cur.fetchall()]

    def query(self, sql: str) -> TableData:
        with self._db.cursor() as cur:
            cur.execute(sql)
            columns = tuple(d[0] for d in cur.description)
            return TableData(columns=columns, rows=tuple(tuple(r) for r in cur.fetchall()))

    def create_schema(self, name: str) -> None:
        _check_name(name, "schema")
        if not name.startswith("parity_"):
            raise ValueError("scratch schemas must start with parity_")
        self.execute(f"CREATE SCHEMA `{self.catalog}`.`{name}`")  # fails if it exists
        self.created.append(name)

    def drop_created(self) -> list[str]:
        """Drop every schema this object created. Returns the ones it could not drop."""
        left = []
        for name in reversed(self.created):
            try:
                self.execute(f"DROP SCHEMA IF EXISTS `{self.catalog}`.`{name}` CASCADE")
            except Exception:  # noqa: BLE001 - keep dropping the rest
                left.append(name)
        self.created = left
        return left

    def load(
        self, schema: str, table: Table, rows: Sequence[Sequence[Any]], columns: Sequence[str]
    ) -> None:
        target = f"`{self.catalog}`.`{schema}`.`{table.name}`"
        self.execute(f"CREATE OR REPLACE TABLE {target} ({databricks_columns(table)})")
        for chunk in _chunks(list(rows), 200):
            cols = ", ".join(f"`{c}`" for c in columns)
            values = ",\n".join(
                "("
                + ", ".join(
                    sql_literal(v, table.column(c)) for v, c in zip(r, columns, strict=True)
                )
                + ")"
                for r in chunk
            )
            self.execute(f"INSERT INTO {target} ({cols}) VALUES\n{values}")


def _chunks(rows: list[Any], size: int) -> Iterator[list[Any]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def databricks_type(c: Column) -> str:
    if c.type == "BIT":
        return "BOOLEAN"
    if c.type in {"TINYINT", "SMALLINT"}:
        return "SMALLINT"  # T-SQL TINYINT is 0..255, Spark's is signed
    if c.type == "INT":
        return "INT"
    if c.type == "BIGINT":
        return "BIGINT"
    if c.type in {"DECIMAL", "NUMERIC"}:
        return f"DECIMAL({c.precision or 18}, {c.scale or 0})"
    if c.type == "MONEY":
        return "DECIMAL(19, 4)"
    if c.type in {"VARCHAR", "NVARCHAR", "CHAR", "NCHAR", "TEXT", "NTEXT"}:
        return "STRING"
    if c.type == "DATE":
        return "DATE"
    if c.type in {"DATETIME", "DATETIME2", "SMALLDATETIME"}:
        return "TIMESTAMP_NTZ"
    if c.type == "FLOAT":
        return "DOUBLE"
    if c.type == "REAL":
        return "FLOAT"
    raise ValueError(f"no Databricks type for {c.type}")


def databricks_columns(table: Table) -> str:
    return ", ".join(
        f"`{c.name}` {databricks_type(c)}{'' if c.nullable else ' NOT NULL'}" for c in table.columns
    )


def sql_literal(value: Any, column: Column) -> str:
    """A SQL literal for one seed value, typed for the column. Built with sqlglot, so strings
    are escaped by the same code that writes Databricks SQL."""
    if value is None:
        return f"CAST(NULL AS {databricks_type(column)})"
    if isinstance(value, bool) or column.type == "BIT":
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | Decimal | float):
        if isinstance(value, float) and value != value:  # NaN
            raise ValueError("NaN seed values are not supported")
        return f"CAST({value} AS {databricks_type(column)})"
    if isinstance(value, datetime):
        return f"TIMESTAMP_NTZ'{value.isoformat(sep=' ')}'"
    if isinstance(value, date):
        return f"DATE'{value.isoformat()}'"
    if isinstance(value, str):
        return exp.Literal.string(value).sql(dialect="databricks")
    raise ValueError(f"unsupported seed value type {type(value).__name__}")


# --- the runner verify_project uses ---------------------------------------------------------


@contextmanager
def _env(values: Mapping[str, str]) -> Iterator[None]:
    previous = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in previous.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class DatabricksRunner:
    """Same interface as TargetRunner: load a seed set, run dbt, read the outputs."""

    def __init__(
        self,
        project_dir: Path,
        tables: Mapping[str, Table],
        work_dir: Path,
        warehouse: Warehouse,
        schemas: ScratchSchemas,
        input_tables: Sequence[Table],
        dbt: Callable[[list[str]], Any] | None = None,
        log: Callable[[str], None] = lambda _: None,
    ) -> None:
        self.project_dir = Path(project_dir)
        self.tables = dict(tables)
        self.work_dir = Path(work_dir)
        self.warehouse = warehouse
        self.schemas = schemas
        self.input_tables = list(input_tables)
        self._dbt_invoke = dbt
        self.log = log

    def run(self, seed: SeedSet, models: Sequence[str]) -> TargetResult:
        scrub = self.warehouse.conn.scrub
        self.log(f"  {seed.label}: loading seed tables")
        for t in self.input_tables:
            data = seed.tables.get(t.qualified)
            rows, columns = (data.rows, data.columns) if data else ((), [c.name for c in t.columns])
            self.warehouse.load(self.schemas.for_legacy(t.schema), t, rows, columns)
        select = " ".join(f"+{m}" for m in models)
        env = {
            ENV_HOST: self.warehouse.conn.host,
            ENV_PATH: self.warehouse.conn.http_path,
            ENV_TOKEN: self.warehouse.conn.token,
        }
        messages: list[str] = []
        with _env(env):
            self.log(f"  {seed.label}: dbt run")
            run = self._dbt("run", select)
            nodes = _results(run)
            ok = {
                n.node.name: n.node.relation_name
                for n in nodes
                if n.node.resource_type == "model" and str(n.status) == "success"
            }
            messages += [
                scrub(f"{n.node.name}: {n.status}: {n.message}")
                for n in nodes
                if str(n.status) != "success"
            ]
            if run.exception is not None:
                messages.append(scrub(f"dbt run: {type(run.exception).__name__}: {run.exception}"))
            built = all(m in ok for m in models)
            messages += [f"{m}: not built" for m in models if m not in ok]
            tests_passed, failed_tests = False, {}
            if built:
                test = self._dbt("test", select)
                failing = [n for n in _results(test) if str(n.status) not in {"pass", "warn"}]
                messages += [f"{n.node.name}: {n.status}" for n in failing]
                for n in failing:
                    for dep in n.node.depends_on.nodes:
                        if dep.startswith("model."):
                            failed_tests.setdefault(dep.split(".")[-1], []).append(n.node.name)
                tests_passed = test.exception is None and not failing
        outputs = {m: self.warehouse.query(f"SELECT * FROM {ok[m]}") for m in models if m in ok}
        return TargetResult(built, tests_passed, outputs, messages, failed_tests)

    def _dbt(self, command: str, select: str) -> Any:
        args = [
            command,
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
        if self._dbt_invoke is not None:
            return self._dbt_invoke(args)
        from dbt.cli.main import dbtRunner

        return dbtRunner().invoke(args)


def _results(result: Any) -> list[Any]:
    res = getattr(result, "result", None)
    return list(getattr(res, "results", None) or [])
