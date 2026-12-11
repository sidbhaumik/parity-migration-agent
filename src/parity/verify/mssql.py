"""Connection settings for the local Docker SQL Server.

The password is read from the environment or the git-ignored `.env`. It is never part of a
repr, an error message or a verification result.
"""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class MssqlUnavailable(RuntimeError):
    """SQL Server is not configured, not reachable or not accepting logins."""


def _load_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


@dataclass(frozen=True)
class MssqlSettings:
    host: str = "127.0.0.1"
    port: int = 1433
    user: str = "sa"
    password: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> MssqlSettings:
        """Process environment wins over the .env file."""
        file_values = _load_env_file(env_file or DEFAULT_ENV_FILE)

        def get(key: str, default: str) -> str:
            return os.environ.get(key) or file_values.get(key) or default

        return cls(
            host=get("MSSQL_HOST", "127.0.0.1"),
            port=int(get("MSSQL_PORT", "1433")),
            user=get("MSSQL_USER", "sa"),
            password=get("MSSQL_SA_PASSWORD", ""),
        )


def require_reachable(settings: MssqlSettings, timeout: float = 1.0) -> None:
    if not settings.password:
        raise MssqlUnavailable("MSSQL_SA_PASSWORD not set (copy .env.example to .env)")
    try:
        with socket.create_connection((settings.host, settings.port), timeout=timeout):
            pass
    except OSError as exc:
        raise MssqlUnavailable(
            f"SQL Server not reachable at {settings.host}:{settings.port} "
            "(run: docker compose up -d)"
        ) from exc


def connect(settings: MssqlSettings, autocommit: bool = True) -> Any:
    """A pymssql connection. Login errors are re-raised without connection details."""
    import pymssql

    try:
        conn = pymssql.connect(
            server=settings.host,
            port=settings.port,
            user=settings.user,
            password=settings.password,
            login_timeout=5,
        )
    except pymssql.OperationalError as exc:
        raise MssqlUnavailable(f"SQL Server not accepting logins: {type(exc).__name__}") from None
    conn.autocommit(autocommit)
    return conn
