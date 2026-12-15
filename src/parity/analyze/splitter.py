"""Split a T-SQL procedure into statements with line numbers.

sqlglot parses simple procedure bodies, but it falls back to raw commands for cursors and
WHILE loops and raises on `INSERT ... EXEC`. Its AST also carries no reliable line numbers.
So statement boundaries come from sqlglot's *tokenizer* (every token has a character offset)
plus a small structural scanner that knows BEGIN/END, IF/ELSE, WHILE and TRY/CATCH. Each
statement is then handed to sqlglot on its own by the analyzer.

Boundary rules for simple statements: a `;` at paren depth 0, an `END` or `ELSE` that closes
the enclosing block, `GO`, or a statement-only keyword (DECLARE, TRUNCATE, WHILE, ...) that
starts a new line.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlglot.dialects.tsql import TSQL
from sqlglot.errors import TokenError
from sqlglot.tokens import Token, TokenType

_TEXTUAL_TYPES = frozenset(
    getattr(TokenType, name)
    for name in (
        "STRING",
        "NATIONAL_STRING",
        "IDENTIFIER",
        "HEX_STRING",
        "BIT_STRING",
        "BYTE_STRING",
        "RAW_STRING",
        "HEREDOC_STRING",
        "UNICODE_STRING",
    )
    if hasattr(TokenType, name)
)
_NAME_TYPES = frozenset({TokenType.VAR, TokenType.IDENTIFIER})

STATEMENT_START = frozenset(
    {
        "SET", "DECLARE", "SELECT", "INSERT", "UPDATE", "DELETE", "MERGE", "TRUNCATE",
        "DROP", "CREATE", "ALTER", "WITH", "IF", "WHILE", "BEGIN", "OPEN", "FETCH",
        "CLOSE", "DEALLOCATE", "EXEC", "EXECUTE", "RETURN", "PRINT", "THROW",
        "RAISERROR", "BREAK", "CONTINUE", "COMMIT", "ROLLBACK",
    }
)  # fmt: skip
# Keywords that never continue a statement when they start a new line.
_HARD_START = frozenset(
    {
        "DECLARE", "TRUNCATE", "OPEN", "CLOSE", "DEALLOCATE", "WHILE", "IF", "RETURN",
        "PRINT", "THROW", "RAISERROR", "BREAK", "CONTINUE", "BEGIN", "COMMIT", "ROLLBACK",
    }
)  # fmt: skip
_SIMPLE_KINDS = {
    "SET": "set", "INSERT": "insert", "UPDATE": "update", "DELETE": "delete",
    "MERGE": "merge", "TRUNCATE": "truncate", "DROP": "drop", "CREATE": "create",
    "ALTER": "alter", "OPEN": "open", "FETCH": "fetch", "CLOSE": "close",
    "DEALLOCATE": "deallocate", "EXEC": "exec", "EXECUTE": "exec", "RETURN": "return",
    "PRINT": "print", "THROW": "throw", "RAISERROR": "raiserror", "BREAK": "break",
    "CONTINUE": "continue", "COMMIT": "commit", "ROLLBACK": "rollback",
}  # fmt: skip
_TRAN_WORDS = frozenset({"TRAN", "TRANSACTION", "DISTRIBUTED"})
CONTROL_KINDS = frozenset({"while", "if", "try_catch", "block"})


# --- tokens ---------------------------------------------------------------------------------


class _Tokenizer(TSQL.Tokenizer):
    # sqlglot swallows everything after a "command" keyword (END, FETCH, GO, ...) into one
    # string token when it follows a `;`. We need every token, so nothing is a command.
    COMMANDS: set[TokenType] = set()


def tokenize(sql: str) -> list[Token]:
    """T-SQL tokens up to the first `GO` batch separator. Unlexable text yields []."""
    try:
        tokens = _Tokenizer(dialect="tsql").tokenize(sql)
    except TokenError:
        return []
    for i, tok in enumerate(tokens):
        if tok.token_type == TokenType.COMMAND and tok.text.upper() == "GO":
            return tokens[:i]
    return tokens


def word(tok: Token) -> str:
    """Upper-cased keyword/name text, or '' for string literals and quoted identifiers."""
    return "" if tok.token_type in _TEXTUAL_TYPES else tok.text.upper()


def is_name(tok: Token) -> bool:
    return tok.token_type in _NAME_TYPES


class LineIndex:
    """Map character offsets to 1-based line numbers."""

    def __init__(self, text: str) -> None:
        self._starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self._starts, offset)


# --- comments -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Comment:
    line: int
    text: str


def find_comments(sql: str) -> list[Comment]:
    """`--` and (nestable) `/* */` comments, skipping string literals and quoted names."""
    lines = LineIndex(sql)
    out: list[Comment] = []
    i, n = 0, len(sql)
    closers = {"'": "'", '"': '"', "[": "]"}
    while i < n:
        ch = sql[i]
        if ch in closers:
            close = closers[ch]
            i += 1
            while i < n:
                if sql[i] == close:
                    if i + 1 < n and sql[i + 1] == close:  # doubled quote escapes itself
                        i += 2
                        continue
                    break
                i += 1
            i += 1
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end == -1 else end
            out.append(Comment(lines.line(i), sql[i + 2 : end].rstrip("\r")))
            i = end
        elif sql.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if sql.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif sql.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            body_end = j - 2 if depth == 0 else n
            out.append(Comment(lines.line(i), sql[i + 2 : body_end]))
            i = j
        else:
            i += 1
    return out


# --- structure ------------------------------------------------------------------------------


@dataclass
class RawStatement:
    """A statement as a token span [first, last] (inclusive, no trailing `;`)."""

    kind: str
    first: int
    last: int
    children: list[RawStatement] = field(default_factory=list)


@dataclass
class ProcedureHeader:
    name: str | None
    parameters: list[str]
    body_start: int  # token index where the body begins


def parse_header(tokens: Sequence[Token]) -> ProcedureHeader:
    """Find `CREATE [OR ALTER] PROC[EDURE] name [params] AS`; without one, the whole text is
    the body."""
    n = len(tokens)
    for i in range(n):
        if word(tokens[i]) != "CREATE":
            continue
        j = i + 1
        if j + 1 < n and word(tokens[j]) == "OR" and word(tokens[j + 1]) == "ALTER":
            j += 2
        if j < n and word(tokens[j]) in {"PROC", "PROCEDURE"}:
            return _header_after(tokens, j + 1)
        break
    return ProcedureHeader(name=None, parameters=[], body_start=0)


def _header_after(tokens: Sequence[Token], i: int) -> ProcedureHeader:
    n = len(tokens)
    parts: list[str] = []
    while i < n and is_name(tokens[i]):
        parts.append(tokens[i].text)
        if i + 1 < n and tokens[i + 1].token_type == TokenType.DOT:
            i += 2
        else:
            i += 1
            break
    params: list[str] = []
    depth = 0
    # Parameters may be wrapped in one pair of parentheses: `p(@a int, @b decimal(9, 2))`.
    param_depth = 1 if i < n and tokens[i].token_type == TokenType.L_PAREN else 0
    while i < n:
        tok = tokens[i]
        if tok.token_type == TokenType.L_PAREN:
            depth += 1
        elif tok.token_type == TokenType.R_PAREN:
            depth = max(0, depth - 1)
        elif depth == 0 and word(tok) == "AS" and word(tokens[i - 1]) in {"EXECUTE", "EXEC"}:
            pass  # WITH EXECUTE AS OWNER | CALLER | SELF | 'user': an option, not the body
        elif depth == 0 and word(tok) == "AS":
            i += 1
            break
        elif (
            depth <= param_depth
            and tok.token_type == TokenType.PARAMETER
            and i + 1 < n
            and is_name(tokens[i + 1])
            and tokens[i - 1].token_type != TokenType.PARAMETER
        ):
            params.append("@" + tokens[i + 1].text)
        i += 1
    return ProcedureHeader(name=".".join(parts) or None, parameters=params, body_start=i)


class _Splitter:
    def __init__(self, tokens: Sequence[Token], lines: LineIndex) -> None:
        self.t = tokens
        self.n = len(tokens)
        self.lines = lines

    def w(self, i: int) -> str:
        return word(self.t[i]) if 0 <= i < self.n else ""

    def is_semi(self, i: int) -> bool:
        return i < self.n and self.t[i].token_type == TokenType.SEMICOLON

    def starts_line(self, i: int) -> bool:
        return i > 0 and self.lines.line(self.t[i].start) > self.lines.line(self.t[i - 1].end)

    def is_plain_begin(self, i: int) -> bool:
        return self.w(i) == "BEGIN" and self.w(i + 1) not in _TRAN_WORDS | {"TRY", "CATCH"}

    # A list of statements, stopping (without consuming) at a word in `stop`.
    def parse_list(self, i: int, stop: frozenset[str]) -> tuple[list[RawStatement], int]:
        out: list[RawStatement] = []
        while i < self.n:
            if self.is_semi(i):
                i += 1
                continue
            if self.w(i) in stop:
                break
            stmt, i = self.parse_statement(i)
            out.append(stmt)
        return out, i

    def parse_statement(self, i: int) -> tuple[RawStatement, int]:
        wd = self.w(i)
        if wd == "BEGIN" and self.w(i + 1) == "TRY":
            return self.parse_try(i)
        if self.is_plain_begin(i):
            children, j = self.parse_list(i + 1, frozenset({"END"}))
            last = min(j, self.n - 1)
            return RawStatement("block", i, last, children), j + 1
        if wd == "WHILE":
            body_at = self.scan_condition(i + 1)
            children, nxt, last = self.parse_body(body_at)
            return RawStatement("while", i, last, children), nxt
        if wd == "IF":
            body_at = self.scan_condition(i + 1)
            children, nxt, last = self.parse_body(body_at)
            k = nxt
            while self.is_semi(k):
                k += 1
            if self.w(k) == "ELSE":
                more, nxt, last = self.parse_body(k + 1)
                children = children + more
            return RawStatement("if", i, last, children), nxt
        return self.parse_simple(i)

    def parse_try(self, i: int) -> tuple[RawStatement, int]:
        end_word = frozenset({"END"})
        children, j = self.parse_list(i + 2, end_word)
        last = min(j, self.n - 1)
        j += 1
        if self.w(j) == "TRY":
            last, j = j, j + 1
        while self.is_semi(j):
            j += 1
        if self.w(j) == "BEGIN" and self.w(j + 1) == "CATCH":
            more, j = self.parse_list(j + 2, end_word)
            children += more
            last = min(j, self.n - 1)
            j += 1
            if self.w(j) == "CATCH":
                last, j = j, j + 1
        return RawStatement("try_catch", i, last, children), j

    def parse_body(self, i: int) -> tuple[list[RawStatement], int, int]:
        """The body of IF/WHILE/ELSE: a BEGIN...END block (flattened) or one statement."""
        while self.is_semi(i):
            i += 1
        if i >= self.n:
            return [], i, self.n - 1
        stmt, nxt = self.parse_statement(i)
        if stmt.kind == "block":
            return stmt.children, nxt, stmt.last
        return [stmt], nxt, stmt.last

    def scan_condition(self, i: int) -> int:
        depth, k = 0, i
        while k < self.n:
            tt = self.t[k].token_type
            if tt == TokenType.L_PAREN:
                depth += 1
            elif tt == TokenType.R_PAREN:
                depth = max(0, depth - 1)
            elif depth == 0 and k > i and self.w(k) in STATEMENT_START:
                return k
            k += 1
        return k

    def parse_simple(self, i: int) -> tuple[RawStatement, int]:
        depth, cases, k = 0, 0, i
        while k < self.n:
            tok = self.t[k]
            tt, wd = tok.token_type, self.w(k)
            if tt == TokenType.L_PAREN:
                depth += 1
            elif tt == TokenType.R_PAREN:
                depth = max(0, depth - 1)
            elif depth == 0:
                if tt == TokenType.SEMICOLON:
                    break
                if wd == "CASE":
                    cases += 1
                elif wd == "END":
                    if not cases:
                        break
                    cases -= 1
                elif (wd == "ELSE" and not cases) or (
                    k > i and wd in _HARD_START and self.starts_line(k)
                ):
                    break
            k += 1
        if k == i:  # stray END/ELSE: consume it so the scan always advances
            return RawStatement("unknown", i, i), i + 1
        nxt = k + 1 if self.is_semi(k) else k
        return RawStatement(classify(self.t, i, k - 1), i, k - 1), nxt


def classify(tokens: Sequence[Token], first: int, last: int) -> str:
    """Statement kind from its leading keywords."""
    if first > last or first >= len(tokens):
        return "unknown"
    lead = word(tokens[first])
    if lead == "DECLARE":
        has_cursor = any(word(tokens[k]) == "CURSOR" for k in range(first, last + 1))
        return "declare_cursor" if has_cursor else "declare"
    if lead == "BEGIN" and first + 1 <= last and word(tokens[first + 1]) in _TRAN_WORDS:
        return "begin_tran"
    if lead in {"SELECT", "WITH"}:
        return _classify_query(tokens, first, last)
    return _SIMPLE_KINDS.get(lead, "unknown")


def _classify_query(tokens: Sequence[Token], first: int, last: int) -> str:
    """SELECT / WITH ... : the first top-level DML keyword decides; SELECT ... INTO is its
    own kind."""
    depth = 0
    main = ""
    for k in range(first, last + 1):
        tt = tokens[k].token_type
        if tt == TokenType.L_PAREN:
            depth += 1
        elif tt == TokenType.R_PAREN:
            depth = max(0, depth - 1)
        elif depth == 0:
            wd = word(tokens[k])
            if not main and wd in {"SELECT", "INSERT", "UPDATE", "DELETE", "MERGE"}:
                main = wd
            elif main == "SELECT" and wd == "INTO":
                return "select_into"
    if main in {"", "SELECT"}:
        return "select"
    return _SIMPLE_KINDS[main]


def split_statements(
    tokens: Sequence[Token], body_start: int, lines: LineIndex
) -> list[RawStatement]:
    """Top-level statements of a procedure body (the outer BEGIN...END is unwrapped)."""
    sp = _Splitter(tokens, lines)
    i = body_start
    while sp.is_semi(i):
        i += 1
    if sp.is_plain_begin(i):
        block, _ = sp.parse_statement(i)
        return block.children
    stmts, _ = sp.parse_list(i, frozenset())
    return stmts
