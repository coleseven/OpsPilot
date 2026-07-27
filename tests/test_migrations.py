"""Alembic runtime-configuration regression tests."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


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
        with engine.connect() as connection:
            version = connection.scalar(text("SELECT version_num FROM alembic_version"))
    finally:
        engine.dispose()

    assert version == "0003_durable_simulator_state"
    assert {
        "alembic_version",
        "tickets",
        "assets",
        "approvals",
        "tool_calls",
        "workflow_runs",
        "workflow_states",
        "remediation_operations",
        "simulator_states",
        "audit_events",
    } <= table_names

    command.downgrade(config, "0002_durable_workflow_runs")
    downgraded_engine = create_engine(runtime_url)
    try:
        downgraded_tables = set(inspect(downgraded_engine).get_table_names())
    finally:
        downgraded_engine.dispose()
    assert "workflow_runs" in downgraded_tables
    assert "remediation_operations" in downgraded_tables
    assert "simulator_states" not in downgraded_tables

    command.upgrade(config, "head")
    upgraded_engine = create_engine(runtime_url)
    try:
        upgraded_tables = set(inspect(upgraded_engine).get_table_names())
    finally:
        upgraded_engine.dispose()
    assert {"workflow_runs", "remediation_operations", "simulator_states"} <= upgraded_tables
