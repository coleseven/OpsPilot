"""Production runtime configuration tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.config import Settings


def test_runtime_defaults_are_safe_and_report_phase_version() -> None:
    settings = Settings()

    assert settings.version == "0.8.0"
    assert settings.environment == "development"
    assert settings.log_level == "INFO"
    assert settings.enable_simulator_controls is False
    assert settings.model_provider == "disabled"


@pytest.mark.parametrize("field_name", ["environment", "log_level"])
def test_runtime_rejects_unknown_environment_and_log_level(field_name: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: "verbose"})


def test_environment_and_log_level_use_canonical_case() -> None:
    settings = Settings.model_validate({"environment": " TEST ", "log_level": " warning "})

    assert settings.environment == "test"
    assert settings.log_level == "WARNING"


def test_simulator_controls_require_explicit_token() -> None:
    with pytest.raises(ValidationError, match="require an admin token"):
        Settings(enable_simulator_controls=True)


def test_production_requires_postgresql_and_disables_simulator_controls() -> None:
    with pytest.raises(ValidationError, match="requires OPSPILOT_DATABASE_URL"):
        Settings(environment="production")

    with pytest.raises(ValidationError, match=r"requires a postgresql\+psycopg"):
        Settings(environment="production", database_url="sqlite:///opspilot.db")

    with pytest.raises(ValidationError, match=r"requires a postgresql\+psycopg"):
        Settings(
            environment="production",
            database_url="postgresql://app:secret@database/opspilot",
        )

    with pytest.raises(ValidationError, match="must be disabled in production"):
        Settings(
            environment="production",
            database_url="postgresql+psycopg://app:secret@database/opspilot",
            admin_token="production-admin-token",
            enable_simulator_controls=True,
        )


def test_valid_production_configuration_redacts_all_secrets() -> None:
    database_secret = "postgresql+psycopg://app:db-password@database/opspilot"
    admin_secret = "production-admin-token"
    approver_secret = "production-approver-token"
    settings = Settings(
        environment="production",
        database_url=database_secret,
        admin_token=admin_secret,
        approver_token=approver_secret,
        approver_actor_id="operator@example.test",
        approver_level="operator",
    )

    serialized = settings.model_dump_json()
    rendered = repr(settings)
    for secret in (database_secret, admin_secret, approver_secret):
        assert secret not in serialized
        assert secret not in rendered


def test_rejected_configuration_does_not_render_secret_inputs() -> None:
    database_secret = "mysql://app:DATABASE-SECRET@database/opspilot"
    approver_secret = "rejected-approver-secret"

    with pytest.raises(ValidationError) as database_error:
        Settings(environment="production", database_url=database_secret)
    with pytest.raises(ValidationError) as approver_error:
        Settings(approver_token=approver_secret)

    assert database_secret not in str(database_error.value)
    assert approver_secret not in str(approver_error.value)


def test_environment_controls_never_enable_implicitly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPSPILOT_ADMIN_TOKEN", "development-admin-token")
    monkeypatch.delenv("OPSPILOT_ENABLE_SIMULATOR_CONTROLS", raising=False)

    settings = Settings.from_env()

    assert settings.enable_simulator_controls is False


def test_environment_rejects_partial_simulator_control_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPSPILOT_ENABLE_SIMULATOR_CONTROLS", "true")
    monkeypatch.delenv("OPSPILOT_ADMIN_TOKEN", raising=False)

    with pytest.raises(ValidationError, match="require an admin token"):
        Settings.from_env()


def test_optional_ollama_provider_is_explicit_and_local_only() -> None:
    with pytest.raises(ValidationError, match="requires OPSPILOT_OLLAMA_MODEL"):
        Settings(model_provider="ollama")
    with pytest.raises(ValidationError, match="localhost-only"):
        Settings(
            model_provider="ollama",
            ollama_model="gemma3",
            ollama_endpoint="https://paid.example.test/api/chat",
            approver_token="local-advisory-reviewer-token",
            approver_actor_id="reviewer@example.test",
            approver_level="admin",
        )
    with pytest.raises(ValidationError, match="requires OPSPILOT_MODEL_PROVIDER"):
        Settings(ollama_model="gemma3")

    with pytest.raises(ValidationError, match="reviewer authentication"):
        Settings(model_provider="ollama", ollama_model="gemma3")

    settings = Settings(
        model_provider="ollama",
        ollama_model="gemma3",
        approver_token="local-advisory-reviewer-token",
        approver_actor_id="reviewer@example.test",
        approver_level="admin",
    )
    assert settings.ollama_endpoint == "http://127.0.0.1:11434/api/chat"


def test_disabled_provider_treats_empty_ollama_model_as_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPSPILOT_MODEL_PROVIDER", "disabled")
    monkeypatch.setenv("OPSPILOT_OLLAMA_MODEL", "")

    settings = Settings.from_env()

    assert settings.ollama_model is None
