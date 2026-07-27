"""Alembic runtime-configuration regression tests."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_alembic_uses_runtime_database_url(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The container migration must target its configured database, not alembic.ini."""

    database_path = tmp_path / "runtime-migration.db"
    runtime_url = f"sqlite:///{database_path}"
    monkeypatch.setenv("OPSPILOT_DATABASE_URL", runtime_url)

    config = Config("alembic.ini")
    command.upgrade(config, "head")

    engine = create_engine(runtime_url)
    try:
        table_names = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert {
        "alembic_version",
        "tickets",
        "assets",
        "approvals",
        "tool_calls",
        "workflow_states",
        "audit_events",
    } <= table_names
