"""Shared fixtures. SQL Server tests skip cleanly when the container is not reachable."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from parity.verify import (
    LegacyOutputs,
    LegacyProject,
    MssqlSettings,
    SeedSet,
    default_seed_sets,
    load_legacy_project,
    run_legacy,
)
from parity.verify.mssql import MssqlUnavailable, connect, require_reachable

REPO_ROOT = Path(__file__).resolve().parent.parent


def _settings_or_skip() -> MssqlSettings:
    settings = MssqlSettings.from_env(REPO_ROOT / ".env")
    try:
        require_reachable(settings)
    except MssqlUnavailable as exc:
        pytest.skip(str(exc))
    return settings


@pytest.fixture
def mssql_conn() -> Iterator[object]:
    """A pymssql connection to the local SQL Server, or skip if unavailable."""
    settings = _settings_or_skip()
    try:
        conn = connect(settings)
    except MssqlUnavailable as exc:
        pytest.skip(str(exc))
    try:
        yield conn
    finally:
        conn.close()


# --- verification harness (session-wide: the legacy side is computed once) -----------------


@pytest.fixture(scope="session")
def legacy_project() -> LegacyProject:
    return load_legacy_project(REPO_ROOT / "fixtures" / "legacy")


@pytest.fixture(scope="session")
def seed_sets(legacy_project: LegacyProject) -> list[SeedSet]:
    """The sample plus two generated families (seeds 0 and 1). Bugs that only show on exact
    half cents or ties at the top of a ranking are caught on most seed numbers but not all,
    so claims rest on more than one."""
    first = default_seed_sets(legacy_project, seed=0)
    second = [s for s in default_seed_sets(legacy_project, seed=1) if s.name != "sample"]
    return first + second


@pytest.fixture(scope="session")
def mssql_settings() -> MssqlSettings:
    return _settings_or_skip()


@pytest.fixture(scope="session")
def legacy_outputs(
    mssql_settings: MssqlSettings, legacy_project: LegacyProject, seed_sets: list[SeedSet]
) -> LegacyOutputs:
    """Every procedure's output on every seed set, from SQL Server."""
    return run_legacy(mssql_settings, legacy_project, seed_sets)
