"""Static regression tests for the local container stack."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(relative_path: str) -> str:
    """Read a checked-in container manifest as UTF-8."""

    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_frontend_image_is_reproducible_and_non_root() -> None:
    dockerfile = read("frontend/Dockerfile")
    dockerignore = read("frontend/.dockerignore")

    assert dockerfile.count("FROM node:22.14.0-bookworm-slim") == 2
    assert "pnpm install --frozen-lockfile" in dockerfile
    assert "node container/emit-standalone.mjs" in dockerfile
    assert "COPY --from=build --chown=node:node /app/dist/standalone/" in dockerfile
    assert "\nUSER node\n" in dockerfile
    assert 'CMD ["node", "container/server.mjs"]' in dockerfile
    assert ".openai" not in dockerignore.splitlines()


def test_frontend_gateway_keeps_api_requests_same_origin() -> None:
    gateway = read("frontend/container/server.mjs")

    assert 'pathname === "/api" || pathname.startsWith("/api/")' in gateway
    assert 'process.env.OPSPILOT_API_UPSTREAM ?? "http://api:8000"' in gateway
    assert 'host: "127.0.0.1"' in gateway
    assert 'request.url === "/healthz"' in gateway
    assert "upstream.username || upstream.password" in gateway


def test_compose_uses_health_ordering_and_persistent_database_storage() -> None:
    compose = read("compose.yaml")

    assert compose.count("condition: service_healthy") == 3
    assert "condition: service_completed_successfully" in compose
    assert 'command: ["alembic", "upgrade", "head"]' in compose
    assert "opspilot-postgres-data:/var/lib/postgresql/data" in compose
    assert compose.rstrip().endswith("opspilot-postgres-data:")
    assert "OPSPILOT_API_UPSTREAM: http://api:8000" in compose
    assert compose.count("no-new-privileges:true") == 4
    assert compose.count("cap_drop:") == 3


def test_compose_requires_external_credentials() -> None:
    compose = read("compose.yaml")

    assert "POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD}" in compose
    required_database_url = (
        "OPSPILOT_DATABASE_URL: ${OPSPILOT_DATABASE_URL:?Set OPSPILOT_DATABASE_URL}"
    )
    assert compose.count(required_database_url) == 2
    assert "postgresql+psycopg://" not in compose


def test_compose_forwards_optional_local_model_configuration() -> None:
    compose = read("compose.yaml")

    assert "OPSPILOT_MODEL_PROVIDER: ${OPSPILOT_MODEL_PROVIDER:-disabled}" in compose
    assert "OPSPILOT_OLLAMA_MODEL: ${OPSPILOT_OLLAMA_MODEL:-}" in compose
    assert (
        "OPSPILOT_OLLAMA_ENDPOINT: ${OPSPILOT_OLLAMA_ENDPOINT:-http://127.0.0.1:11434/api/chat}"
    ) in compose
