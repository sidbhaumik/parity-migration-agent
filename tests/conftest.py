"""Shared fixtures. SQL Server tests skip cleanly when the container is not reachable."""

import os
import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines from a .env file; missing file yields {}."""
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


def _mssql_settings() -> dict[str, str]:
    """Connection settings: process environment wins over .env."""
    env = _load_env_file(REPO_ROOT / ".env")
    keys = ("MSSQL_HOST", "MSSQL_PORT", "MSSQL_USER", "MSSQL_SA_PASSWORD")
    merged = {k: os.environ.get(k, env.get(k, "")) for k in keys}
    merged["MSSQL_HOST"] = merged["MSSQL_HOST"] or "127.0.0.1"
    merged["MSSQL_PORT"] = merged["MSSQL_PORT"] or "1433"
    merged["MSSQL_USER"] = merged["MSSQL_USER"] or "sa"
    return merged


def _port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


@pytest.fixture
def mssql_conn() -> Iterator[object]:
    """A pymssql connection to the local SQL Server, or skip if unavailable."""
    settings = _mssql_settings()
    host, port = settings["MSSQL_HOST"], int(settings["MSSQL_PORT"])
    if not settings["MSSQL_SA_PASSWORD"]:
        pytest.skip("MSSQL_SA_PASSWORD not set (copy .env.example to .env)")
    if not _port_open(host, port):
        pytest.skip(f"SQL Server not reachable at {host}:{port} (run: docker compose up -d)")

    import pymssql

    try:
        conn = pymssql.connect(
            server=host,
            port=port,
            user=settings["MSSQL_USER"],
            password=settings["MSSQL_SA_PASSWORD"],
            login_timeout=5,
        )
    except pymssql.OperationalError as exc:
        pytest.skip(f"SQL Server not accepting logins yet: {type(exc).__name__}")
    try:
        yield conn
    finally:
        conn.close()
