"""Smoke test: the package and its subpackages import."""

import importlib

import pytest

import parity


def test_version() -> None:
    assert parity.__version__


@pytest.mark.parametrize(
    "module",
    [
        "parity.analyze",
        "parity.verify",
        "parity.tools",
        "parity.report",
        "parity.agent",
        "parity.cli",
    ],
)
def test_subpackages_import(module: str) -> None:
    importlib.import_module(module)
