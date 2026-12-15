"""Build `procedures/` for the WideWorldImporters OLTP triage from `source/`.

`source/` holds the 135 stored procedures of microsoft/sql-server-samples' WWI OLTP project
(MIT), unmodified. This script writes one file per procedure to `procedures/`, named
`<Schema>.<Name>.sql`. Its only edits, listed in README.md:

1. the UTF-8 byte order mark and CRLF line endings are removed;
2. only the batch holding `CREATE PROCEDURE` is kept (7 DataLoadSimulation files start with
   a `DROP PROCEDURE IF EXISTS ... GO` batch and a comment).

There is no schema.sql: the triage needs no tables. Re-run after changing the rules:

    uv run python fixtures/wwi_oltp/build.py
"""

from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source"
OUT = HERE / "procedures"

_GO = re.compile(r"^\s*GO\s*$", re.IGNORECASE | re.MULTILINE)
_CREATE = re.compile(r"^\s*CREATE\s+PROC(EDURE)?\b", re.IGNORECASE | re.MULTILINE)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def procedure_batch(text: str) -> str:
    batches = [b for b in _GO.split(text) if _CREATE.search(b)]
    if len(batches) != 1:
        raise ValueError(f"expected one CREATE PROCEDURE batch, found {len(batches)}")
    return batches[0].strip("\n") + "\n"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.sql"):
        old.unlink()
    files = sorted(SOURCE.glob("*/Stored Procedures/*.sql"))
    for path in files:
        schema = path.parent.parent.name
        (OUT / f"{schema}.{path.stem}.sql").write_text(procedure_batch(read(path)))
    print(f"wrote {len(files)} procedures to {OUT.relative_to(HERE.parent.parent)}")


if __name__ == "__main__":
    main()
