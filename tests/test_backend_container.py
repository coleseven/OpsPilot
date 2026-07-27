"""Static safety checks for the backend production image."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_backend_image_is_non_root_health_checked_and_migration_capable() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert dockerfile.startswith("FROM python:3.12-slim\n")
    assert "COPY alembic.ini ./" in dockerfile
    assert "COPY migrations ./migrations" in dockerfile
    assert "\nUSER 10001:10001\n" in dockerfile
    assert "HEALTHCHECK " in dockerfile
    assert "http://127.0.0.1:8000/health/live" in dockerfile
    assert '"backend.main:create_app", "--factory"' in dockerfile
    assert '"--no-access-log"' in dockerfile
