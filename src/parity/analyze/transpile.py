"""sqlglot T-SQL -> DuckDB, one statement at a time, with the hazards it must not hide.

sqlglot translates syntax, not semantics. Each result says whether the DuckDB text is safe
as is (`ok`), needs a human or agent to check a known semantic difference (`warning`), cannot
be expressed as a single DuckDB statement (`untranslatable`), or has no DuckDB meaning at all
(`skipped`, e.g. `SET NOCOUNT ON`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError

from parity.analyze.analyzer import ProcedureAnalysis, parse_statement, quiet_sqlglot
from parity.analyze.splitter import CONTROL_KINDS, classify, tokenize, word

TranspileStatus = Literal["ok", "warning", "untranslatable", "skipped"]

_CURSOR_KINDS = frozenset({"declare_cursor", "open", "fetch", "close", "deallocate"})
_PROCEDURAL_KINDS = frozenset(
    {"return", "print", "throw", "raiserror", "break", "continue", "begin_tran", "commit",
     "rollback", "unknown"}
)  # fmt: skip
_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.In, exp.Like)


class TranspiledStatement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    index: int  # position among the procedure's top-level statements
    line: int  # first line of the statement in the legacy file
    kind: str
    tsql: str
    duckdb: str | None
    status: TranspileStatus
    reasons: list[str]  # why it is not plain `ok`
    fixes: list[str]  # rewrites applied on top of sqlglot's output


def transpile(analysis: ProcedureAnalysis) -> list[TranspiledStatement]:
    """One result per top-level statement of the procedure, in order."""
    return [_transpile(i, s.start_line, s.kind, s.sql) for i, s in enumerate(analysis.statements)]


def transpile_sql(sql: str, line: int = 1) -> TranspiledStatement:
    """Transpile a single T-SQL statement. Never raises."""
    tokens = tokenize(sql)
    kind = classify(tokens, 0, len(tokens) - 1) if tokens else "unknown"
    if kind == "unknown" and tokens and word(tokens[0]) in {"WHILE", "IF"}:
        kind = word(tokens[0]).lower()
    return _transpile(0, line, kind, sql)


# --- core -----------------------------------------------------------------------------------


def _result(
    index: int,
    line: int,
    kind: str,
    sql: str,
    status: TranspileStatus,
    reasons: list[str],
    duckdb: str | None = None,
    fixes: list[str] | None = None,
) -> TranspiledStatement:
    return TranspiledStatement(
        index=index,
        line=line,
        kind=kind,
        tsql=sql,
        duckdb=duckdb,
        status=status,
        reasons=reasons,
        fixes=fixes or [],
    )


def _procedural_reason(kind: str, sql: str) -> tuple[TranspileStatus, str] | None:
    words = [word(t) for t in tokenize(sql)]
    if "SP_EXECUTESQL" in words or ("EXEC" in words or "EXECUTE" in words) and kind != "exec":
        return "untranslatable", "dynamic SQL: the statement text is only known at run time"
    if kind in CONTROL_KINDS:
        return "untranslatable", (
            f"procedural control flow ({kind}): rewrite as set-based SQL in a dbt model"
        )
    if kind in _CURSOR_KINDS:
        return (
            "untranslatable",
            "cursor operation: rewrite the row-by-row loop as a set-based query",
        )
    if kind == "declare":
        return "untranslatable", "procedural variable declaration: DuckDB SQL has no variables"
    if kind == "exec":
        is_dynamic = len(words) > 1 and words[1] in {"", "("} or "SP_EXECUTESQL" in words
        reason = "dynamic SQL" if is_dynamic else "procedure call"
        return "untranslatable", f"{reason}: EXEC has no DuckDB equivalent"
    if kind == "set":
        if len(words) >= 2 and words[1] not in {"@", ""}:
            return "skipped", "session option: no DuckDB equivalent, not needed in dbt"
        return "untranslatable", "procedural variable assignment: DuckDB SQL has no variables"
    if kind in _PROCEDURAL_KINDS:
        return "untranslatable", f"procedural statement ({kind}): no DuckDB equivalent"
    return None


def _transpile(index: int, line: int, kind: str, sql: str) -> TranspiledStatement:
    early = _procedural_reason(kind, sql)
    if early is not None:
        status, reason = early
        return _result(index, line, kind, sql, status, [reason])

    ast = parse_statement(sql)
    if ast is None:
        return _result(
            index, line, kind, sql, "untranslatable", ["sqlglot could not parse this statement"]
        )
    if ast.find(exp.Parameter, exp.Placeholder):
        return _result(
            index,
            line,
            kind,
            sql,
            "untranslatable",
            ["references procedural variables (@name): rewrite them as columns or constants"],
        )

    fixes: list[str] = []
    ast = _fix_bit(ast, fixes)
    ast = _fix_string_concat(ast, fixes)
    reasons = _semantic_warnings(ast, sql)

    with quiet_sqlglot():
        try:
            # comments=False: legacy comments are untrusted text and stay out of new SQL.
            duckdb = ast.sql(dialect="duckdb", unsupported_level=ErrorLevel.RAISE, comments=False)
        except SqlglotError as err:
            msg = str(err).splitlines()[0] if str(err) else type(err).__name__
            return _result(
                index, line, kind, sql, "untranslatable", [f"sqlglot cannot emit DuckDB: {msg}"]
            )
    if not duckdb.strip():
        return _result(index, line, kind, sql, "untranslatable", ["sqlglot produced no DuckDB SQL"])
    status: TranspileStatus = "warning" if reasons else "ok"
    return _result(index, line, kind, sql, status, reasons, duckdb=duckdb, fixes=fixes)


# --- rewrites -------------------------------------------------------------------------------


def _fix_bit(ast: exp.Expression, fixes: list[str]) -> exp.Expression:
    """T-SQL BIT is a boolean flag; sqlglot keeps BIT, which in DuckDB is a bit string."""

    def swap(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.DataType) and node.this == exp.DataType.Type.BIT:
            if "BIT -> BOOLEAN" not in fixes:
                fixes.append("BIT -> BOOLEAN")
            return exp.DataType.build("BOOLEAN")
        return node

    return ast.transform(swap)


def _is_string_expr(node: exp.Expression) -> bool:
    return (isinstance(node, exp.Literal) and node.is_string) or isinstance(node, exp.DPipe)


def _fix_string_concat(ast: exp.Expression, fixes: list[str]) -> exp.Expression:
    """T-SQL `'a' + col` concatenates (NULL if either side is NULL); DuckDB `+` does not
    accept strings, `||` does and has the same NULL behaviour. Only rewritten when an
    operand is visibly a string; `col + col` on two string columns cannot be detected here."""

    # Children first, so `a + ' ' + b` (parsed as (a + ' ') + b) is rewritten whole.
    for node in reversed(list(ast.find_all(exp.Add, bfs=False))):
        if _is_string_expr(node.left) or _is_string_expr(node.right):
            if "string + -> ||" not in fixes:
                fixes.append("string + -> ||")
            pipe = exp.DPipe(this=node.left, expression=node.right, safe=False)
            if node is ast:
                return pipe
            node.replace(pipe)
    return ast


def _semantic_warnings(ast: exp.Expression, sql: str) -> list[str]:
    reasons: list[str] = []
    words = {word(t) for t in tokenize(sql)}
    if ast.find(exp.Div):
        reasons.append(
            "division: T-SQL `/` truncates when both operands are integers and keeps exact "
            "decimal arithmetic; DuckDB `/` returns a DOUBLE (use `//` for integer division "
            "and check rounding)"
        )
    if "ISNULL" in words:
        reasons.append(
            "ISNULL typing: ISNULL(a, b) returns a's type, so b can be truncated (e.g. "
            "'unknown' into VARCHAR(6)); the emitted COALESCE uses the wider type"
        )
    if "ROUND" in words:
        reasons.append(
            "ROUND: T-SQL rounds exact decimals half away from zero; in DuckDB the argument "
            "may already be a DOUBLE"
        )
    if any(
        isinstance(node, _COMPARISONS)
        and any(
            isinstance(side, exp.Literal) and side.is_string for side in node.iter_expressions()
        )
        for node in ast.walk()
    ):
        reasons.append(
            "string comparison: SQL Server's default collation is case-insensitive and "
            "ignores trailing spaces; DuckDB compares exactly"
        )
    temps = sorted(
        {
            t.name
            for t in ast.find_all(exp.Table)
            if isinstance(t.this, exp.Identifier) and t.this.args.get("temporary")
        }
    )
    if temps:
        names = ", ".join(f"#{t}" for t in temps)
        reasons.append(
            f"temp table {names}: becomes a DuckDB temporary table; in dbt use a model or CTE"
        )
    if isinstance(ast, exp.Merge):
        reasons.append(
            "MERGE: reads and mutates the existing target, so a dbt model needs the prior "
            "target state (incremental model or snapshot); keep the NULL behaviour of the "
            "match conditions"
        )
    return reasons
