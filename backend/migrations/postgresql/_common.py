"""Helpers for the PostgreSQL twins."""

import importlib.util
from pathlib import Path

from sqlalchemy import inspect


def original(version: int):
    """The SQLite migration with this number (to reuse its data, never its SQL)."""
    p = next((Path(__file__).resolve().parents[1]).glob(f"{version:04d}_*.py"))
    spec = importlib.util.spec_from_file_location(f"_orig_{version:04d}", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tables(conn) -> set[str]:
    return set(inspect(conn).get_table_names())


def columns(conn, table: str) -> set[str]:
    return {c["name"] for c in inspect(conn).get_columns(table)}
