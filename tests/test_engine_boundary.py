"""SPEC section 3: the engine must stay free of I/O and of the rest of f1game."""

import ast
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).parents[1] / "src" / "f1game" / "engine"
ALLOWED_THIRD_PARTY = {"numpy"}
FORBIDDEN_STDLIB = {"sqlite3", "socket", "http", "urllib", "ftplib", "asyncio", "subprocess", "dbm"}


def violations(source: str) -> list[str]:
    """Imports in `source` that the engine is not allowed to make."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level == 1:
                continue  # sibling module inside engine/
            if node.level > 1:
                found.append("." * node.level + (node.module or ""))
                continue
            module = node.module or ""
            names = (
                [f"f1game.{alias.name}" for alias in node.names] if module == "f1game" else [module]
            )
        else:
            continue
        found.extend(name for name in names if not allowed(name))
    return found


def allowed(name: str) -> bool:
    root = name.split(".")[0]
    if root == "f1game":
        return name == "f1game.engine" or name.startswith("f1game.engine.")
    if root in ALLOWED_THIRD_PARTY:
        return True
    return root in sys.stdlib_module_names and root not in FORBIDDEN_STDLIB


def test_engine_imports_nothing_forbidden() -> None:
    files = list(ENGINE.rglob("*.py"))
    assert files
    assert {f.name: v for f in files if (v := violations(f.read_text()))} == {}


@pytest.mark.parametrize(
    "source",
    [
        "import f1game.ingest",
        "from f1game import models",
        "from f1game.api.app import app",
        "from .. import ingest",
        "from ..models import fit",
        "import duckdb",
        "import sqlite3",
        "from fastapi import FastAPI",
    ],
)
def test_check_catches_forbidden_imports(source: str) -> None:
    assert violations(source)


@pytest.mark.parametrize(
    "source",
    ["import math", "import numpy as np", "from f1game.engine import x", "from .state import S"],
)
def test_check_accepts_allowed_imports(source: str) -> None:
    assert violations(source) == []
