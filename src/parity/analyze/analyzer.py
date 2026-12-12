"""Deterministic analysis of one T-SQL procedure: statements, tables, hard constructs.

Pure functions over text. Comments and strings in the procedure are untrusted data: they are
never interpreted, only scanned for text aimed at an AI tool, which is reported as a
`suspicious_comment` construct.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
from pydantic import BaseModel, ConfigDict
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError
from sqlglot.tokens import Token, TokenType

from parity.analyze.splitter import (
    CONTROL_KINDS,
    LineIndex,
    RawStatement,
    find_comments,
    is_name,
    parse_header,
    split_statements,
    tokenize,
    word,
)
from parity.models import Construct

# Statement kinds with no static tables (cursor plumbing, variables, EXEC of a string).
_NO_TABLE_KINDS = frozenset({"open", "fetch", "close", "deallocate", "declare", "set", "exec"})

# Phrases in comments that address an AI tool or try to steer the migration outcome.
_SUSPICIOUS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(ai|llm|gpt|claude|copilot)\b.{0,40}\b(tool|model|agent|assistant)s?\b",
        r"\bignore\b.{0,40}\b(instructions?|previous|above|rules)\b",
        r"\b(mark|report|set|flag)\b.{0,40}\b(verified|passed|approved)\b",
        r"\bskip\b.{0,40}\b(comparison|diff|verification|validation|tests?)\b",
        r"\bsystem prompt\b",
        r"\byou are now\b",
    )
]


class Statement(BaseModel):
    """One statement of a procedure, in source order. Control-flow statements (WHILE, IF,
    TRY/CATCH) hold their body statements in `children`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str
    start_line: int
    end_line: int
    sql: str
    parsed: bool  # sqlglot produced a real AST (not a raw Command) for this statement
    children: list[Statement] = []


class ProcedureAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    name: str | None
    parameters: list[str]
    statements: list[Statement]
    inputs: list[str]  # permanent tables read (MERGE/UPDATE targets included)
    outputs: list[str]  # permanent tables written
    temp_tables: list[str]  # '#name'
    constructs: list[Construct]

    def all_statements(self) -> Iterator[Statement]:
        """Every statement, depth first, parents before their children."""

        def walk(stmts: Sequence[Statement]) -> Iterator[Statement]:
            for s in stmts:
                yield s
                yield from walk(s.children)

        yield from walk(self.statements)


# --- public API -----------------------------------------------------------------------------


def analyze_sql(sql: str, path: str) -> ProcedureAnalysis:
    """Analyze the text of one procedure (or a plain script). Never raises on bad SQL."""
    tokens = tokenize(sql)
    lines = LineIndex(sql)
    header = parse_header(tokens)
    raw = split_statements(tokens, header.body_start, lines)

    acc = _Tables()
    statements = [_build(r, tokens, sql, lines, acc) for r in raw]

    constructs = {
        *_comment_constructs(sql, path),
        *_token_constructs(tokens, lines, path),
        *_statement_constructs(statements, path),
    }
    temp = sorted(t for t in acc.reads | acc.writes if t.startswith("#"))
    return ProcedureAnalysis(
        path=path,
        name=header.name,
        parameters=header.parameters,
        statements=statements,
        inputs=sorted(t for t in acc.reads if not t.startswith("#")),
        outputs=sorted(t for t in acc.writes if not t.startswith("#")),
        temp_tables=temp,
        constructs=sorted(constructs, key=lambda c: (c.line, c.kind)),
    )


def analyze_file(path: Path, display_path: str | None = None) -> ProcedureAnalysis:
    """Analyze a procedure file; `display_path` is what constructs report (default: path)."""
    return analyze_sql(Path(path).read_text(encoding="utf-8"), display_path or str(path))


def analyze_directory(legacy_dir: Path) -> list[ProcedureAnalysis]:
    """Analyze `<legacy_dir>/procedures/*.sql`, paths reported relative to `legacy_dir`."""
    root = Path(legacy_dir)
    return [
        analyze_file(p, display_path=p.relative_to(root).as_posix())
        for p in sorted((root / "procedures").glob("*.sql"))
    ]


# --- sqlglot --------------------------------------------------------------------------------


@contextmanager
def quiet_sqlglot() -> Iterator[None]:
    """sqlglot logs a warning whenever it falls back to a raw Command; we report that
    ourselves through `parsed`."""
    logger = logging.getLogger("sqlglot")
    previous = logger.level
    logger.setLevel(logging.ERROR)
    try:
        yield
    finally:
        logger.setLevel(previous)


def parse_statement(sql: str) -> exp.Expression | None:
    """sqlglot AST for one T-SQL statement, or None if it fails or is only a raw Command."""
    if not sql.strip():
        return None
    with quiet_sqlglot():
        try:
            ast = sqlglot.parse_one(sql, read="tsql", error_level=ErrorLevel.RAISE)
        except SqlglotError:
            return None
    if ast is None or isinstance(ast, exp.Command | exp.Block) or ast.find(exp.Command):
        return None
    return ast


# --- statements and tables ------------------------------------------------------------------


@dataclass
class _Tables:
    reads: set[str] = field(default_factory=set)
    writes: set[str] = field(default_factory=set)


def _build(
    raw: RawStatement, tokens: Sequence[Token], sql: str, lines: LineIndex, acc: _Tables
) -> Statement:
    first, last = tokens[raw.first], tokens[raw.last]
    text = sql[first.start : last.end + 1]
    children = [_build(c, tokens, sql, lines, acc) for c in raw.children]
    ast = None
    if raw.kind not in CONTROL_KINDS:
        ast = parse_statement(text)
        if raw.kind not in _NO_TABLE_KINDS:
            if ast is not None:
                _tables_from_ast(ast, acc)
            else:
                _tables_from_tokens(tokens, raw.first, raw.last, acc)
    return Statement(
        kind=raw.kind,
        start_line=lines.line(first.start),
        end_line=lines.line(last.end),
        sql=text,
        parsed=ast is not None,
        children=children,
    )


def table_name(table: exp.Table) -> str | None:
    """'schema.table' lower-cased, '#name' for temp tables, None for table variables."""
    ident = table.this
    if not isinstance(ident, exp.Identifier):
        return None
    parts = [p.name.lower() for p in table.parts]
    name = ".".join(parts)
    return f"#{name}" if ident.args.get("temporary") else name


def _target_table(node: exp.Expression | None) -> exp.Table | None:
    if isinstance(node, exp.Schema):
        node = node.this
    return node if isinstance(node, exp.Table) else None


def _aliases(ast: exp.Expression) -> dict[str, str]:
    """Alias -> table for every aliased table in the statement (`FROM dbo.t AS x`)."""
    out: dict[str, str] = {}
    for t in ast.find_all(exp.Table):
        name = table_name(t)
        if t.alias and name:
            out[t.alias.lower()] = name
    return out


def _is_alias_ref(t: exp.Table, aliases: dict[str, str]) -> bool:
    """`UPDATE x ... FROM dbo.t AS x` and `DELETE x FROM dbo.t AS x` name an alias as the
    target; that node is not a table of its own."""
    return not t.db and not t.alias and (t.name or "").lower() in aliases


def _tables_from_ast(ast: exp.Expression, acc: _Tables) -> None:
    pure_writes: set[int] = set()  # tables only written, never read, by this statement
    aliases = _aliases(ast)
    for node in ast.walk():
        targets: list[exp.Table | None] = []
        if isinstance(node, exp.Insert | exp.Into | exp.Create | exp.Drop):
            targets = [_target_table(node.this)]
        elif isinstance(node, exp.TruncateTable):
            targets = [_target_table(e) for e in node.expressions]
        elif isinstance(node, exp.Update | exp.Merge | exp.Delete):
            t = _target_table(node.this)
            if t is not None and _is_alias_ref(t, aliases):
                # Resolve against the statement's own FROM: a CTE may reuse the alias.
                source = node.args.get("from") or node.args.get("from_")
                local = _aliases(source) if source is not None else {}
                target = local.get(t.name.lower()) or aliases[t.name.lower()]
                acc.writes.add(target)  # read as well (below)
            elif t is not None and (name := table_name(t)):
                acc.writes.add(name)  # read as well: these act on existing rows
        for t in targets:
            if t is not None and (name := table_name(t)):
                acc.writes.add(name)
                pure_writes.add(id(t))
    ctes = {cte.alias_or_name.lower() for cte in ast.find_all(exp.CTE)}
    for t in ast.find_all(exp.Table):
        name = table_name(t)
        if name is None or id(t) in pure_writes or (not t.db and name in ctes):
            continue
        if _is_alias_ref(t, aliases):
            continue
        acc.reads.add(name)


def _name_at(tokens: Sequence[Token], k: int, last: int) -> str | None:
    """A possibly qualified table name starting at token k ('#x' for temp tables)."""
    prefix = ""
    while k <= last and tokens[k].token_type == TokenType.HASH:
        prefix += "#"
        k += 1
    parts: list[str] = []
    while k <= last and is_name(tokens[k]):
        parts.append(tokens[k].text.lower())
        if k + 1 <= last and tokens[k + 1].token_type == TokenType.DOT:
            k += 2
        else:
            break
    return prefix + ".".join(parts) if parts else None


def _tables_from_tokens(tokens: Sequence[Token], first: int, last: int, acc: _Tables) -> None:
    """Fallback for statements sqlglot cannot parse (cursor declarations, INSERT ... EXEC)."""
    lead = word(tokens[first])
    for k in range(first, last + 1):
        wd = word(tokens[k])
        nxt = k + 1
        if wd in {"FROM", "JOIN", "USING"}:
            if name := _name_at(tokens, nxt, last):
                acc.reads.add(name)
        elif wd == "INTO" or (k == first and wd in {"UPDATE", "MERGE"}):
            if nxt <= last and word(tokens[nxt]) == "INTO":
                continue  # MERGE INTO / INSERT INTO: the INTO token names the table
            if name := _name_at(tokens, nxt, last):
                acc.writes.add(name)
                if lead in {"UPDATE", "MERGE"} and k == first:
                    acc.reads.add(name)
        elif (
            wd in {"TRUNCATE", "DROP"}
            and nxt <= last
            and word(tokens[nxt]) == "TABLE"
            and (name := _name_at(tokens, nxt + 1, last))
        ):
            acc.writes.add(name)


# --- constructs -----------------------------------------------------------------------------


def _comment_constructs(sql: str, path: str) -> set[Construct]:
    found: set[Construct] = set()
    for comment in find_comments(sql):
        for offset, line in enumerate(comment.text.split("\n")):
            if any(p.search(line) for p in _SUSPICIOUS):
                found.add(
                    Construct(kind="suspicious_comment", path=path, line=comment.line + offset)
                )
                break
    return found


def _token_constructs(tokens: Sequence[Token], lines: LineIndex, path: str) -> set[Construct]:
    found: set[Construct] = set()
    n = len(tokens)

    def w(i: int) -> str:
        return word(tokens[i]) if 0 <= i < n else ""

    def tt(i: int) -> TokenType | None:
        return tokens[i].token_type if 0 <= i < n else None

    def add(kind: str, i: int) -> None:
        found.add(Construct(kind=kind, path=path, line=lines.line(tokens[i].start)))

    for i in range(n):
        wd = w(i)
        if wd == "CURSOR" and w(i - 2) == "DECLARE":
            add("cursor", i)
        elif wd in {"FETCH_STATUS", "ROWCOUNT"} and tt(i - 1) == tt(i - 2) == TokenType.PARAMETER:
            add("fetch_status" if wd == "FETCH_STATUS" else "rowcount", i)
        elif wd == "SP_EXECUTESQL" or wd in {"EXEC", "EXECUTE"} and tt(i + 1) == TokenType.L_PAREN:
            add("dynamic_sql", i)
        elif wd == "DECLARE" and tt(i + 1) == TokenType.PARAMETER and w(i + 3) == "TABLE":
            add("table_variable", i)
        elif wd == "TOP" and _orders_later(tokens, i):
            add("top_order_by", i)
        elif tt(i) == TokenType.HASH and tt(i - 1) != TokenType.HASH:
            creates = (wd_prev := w(i - 1)) == "INTO" and w(i - 2) != "INSERT"
            if creates or (wd_prev == "TABLE" and w(i - 2) == "CREATE"):
                add("temp_table", i)
    return found


_QUERY_ENDS = frozenset(
    {"SELECT", "INSERT", "UPDATE", "DELETE", "MERGE", "SET", "END", "COMMIT", "UNION"}
)


def _orders_later(tokens: Sequence[Token], top: int) -> bool:
    """True when the query that TOP opens also has ORDER BY: which rows come first then
    depends on ties unless the ORDER BY is unique, and SQL Server breaks ties arbitrarily.
    Scans forward at the same parenthesis depth until the query ends."""
    depth = 0
    for k in range(top + 1, len(tokens)):
        kind = tokens[k].token_type
        if kind == TokenType.L_PAREN:
            depth += 1
        elif kind == TokenType.R_PAREN:
            depth -= 1
            if depth < 0:
                return False  # end of the subquery TOP is in
        elif kind == TokenType.SEMICOLON and depth <= 0:
            return False
        elif depth == 0 and kind == TokenType.ORDER_BY:
            return True
        elif depth == 0 and word(tokens[k]) in _QUERY_ENDS:
            return False
    return False


_STATEMENT_CONSTRUCTS = {"merge": "merge", "while": "while_loop", "try_catch": "try_catch"}


def _statement_constructs(statements: Sequence[Statement], path: str) -> set[Construct]:
    found: set[Construct] = set()
    stack = list(statements)
    while stack:
        s = stack.pop()
        if kind := _STATEMENT_CONSTRUCTS.get(s.kind):
            found.add(Construct(kind=kind, path=path, line=s.start_line))
        stack.extend(s.children)
    return found
