"""Baseline: the schema as of PHASE 8 (created by SQLAlchemy create_all + _add_missing_columns).
Nothing to change; recorded so later migrations have a starting point."""

VERSION = 1
NAME = "baseline (PHASE 8 schema)"


def upgrade(conn) -> None:  # noqa: ARG001
    return None
