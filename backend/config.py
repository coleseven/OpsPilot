"""Application settings and environment management."""

from __future__ import annotations

import os
import secrets
from typing import Literal, Self

from pydantic import ConfigDict, Field, SecretStr, field_validator, model_validator

from backend.models.base import ContractModel
from backend.models.enums import ApprovalLevel

EnvironmentName = Literal["development", "test", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
ModelProviderName = Literal["disabled", "ollama"]


class Settings(ContractModel):
    """Runtime settings for the OpsPilot application."""

    model_config = ConfigDict(hide_input_in_errors=True)

    app_name: str = "OpsPilot API"
    version: Literal["0.8.0"] = "0.8.0"
    environment: EnvironmentName = "development"
    log_level: LogLevel = "INFO"
    database_url: SecretStr | None = Field(default=None, min_length=1)
    admin_token: SecretStr | None = Field(default=None, min_length=16)
    enable_simulator_controls: bool = Field(default=False)
    approver_token: SecretStr | None = Field(default=None, min_length=16)
    approver_actor_id: str | None = Field(default=None, min_length=1)
    approver_level: ApprovalLevel | None = None
    model_provider: ModelProviderName = "disabled"
    ollama_model: str | None = Field(default=None, min_length=1, max_length=200)
    ollama_endpoint: str = "http://127.0.0.1:11434/api/chat"

    @field_validator(
        "admin_token",
        "approver_token",
        "approver_actor_id",
        "approver_level",
        "ollama_model",
        mode="before",
    )
    @classmethod
    def _empty_optional_value_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("environment", mode="before")
    @classmethod
    def _normalize_environment(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _validate_controls(self) -> Self:
        if self.enable_simulator_controls and self.admin_token is None:
            raise ValueError("simulator controls require an admin token")
        if self.environment == "production":
            if self.database_url is None:
                raise ValueError("production requires OPSPILOT_DATABASE_URL")
            database_url = self.database_url.get_secret_value()
            if not database_url.startswith("postgresql+psycopg://"):
                raise ValueError("production requires a postgresql+psycopg database URL")
            if self.enable_simulator_controls:
                raise ValueError("simulator controls must be disabled in production")
        approver_values = (
            self.approver_token,
            self.approver_actor_id,
            self.approver_level,
        )
        if any(value is not None for value in approver_values) and not all(
            value is not None for value in approver_values
        ):
            raise ValueError(
                "approver token, actor ID, and approval level must be configured together"
            )
        if self.model_provider == "disabled":
            if self.ollama_model is not None:
                raise ValueError("ollama model requires OPSPILOT_MODEL_PROVIDER=ollama")
        else:
            if self.ollama_model is None:
                raise ValueError("Ollama provider requires OPSPILOT_OLLAMA_MODEL")
            if not all(value is not None for value in approver_values):
                raise ValueError("Ollama advisory requires configured reviewer authentication")
            from backend.providers import OllamaProviderConfig

            OllamaProviderConfig(
                model=self.ollama_model,
                endpoint=self.ollama_endpoint,
            )
        return self

    def verify_admin_token(self, provided_token: str | None) -> bool:
        """Perform a constant-time comparison of the provided token with the configured token."""
        if not self.admin_token or not provided_token:
            return False
        return secrets.compare_digest(self.admin_token.get_secret_value(), provided_token)

    def database_connection_url(self) -> str | None:
        """Return the database URL only at the engine-construction boundary."""

        return self.database_url.get_secret_value() if self.database_url is not None else None

    @classmethod
    def from_env(cls) -> Settings:
        """Construct settings safely from environment variables."""
        admin_token = os.getenv("OPSPILOT_ADMIN_TOKEN")
        raw_enable = os.getenv("OPSPILOT_ENABLE_SIMULATOR_CONTROLS")
        if raw_enable is not None:
            normalized = raw_enable.strip().lower()
            if normalized not in {"true", "1", "yes", "on", "false", "0", "no", "off"}:
                raise ValueError("OPSPILOT_ENABLE_SIMULATOR_CONTROLS must be a boolean value")
            enable_controls = normalized in {"true", "1", "yes", "on"}
        else:
            enable_controls = False

        return cls(
            environment=os.getenv("OPSPILOT_ENV", "development"),
            log_level=os.getenv("OPSPILOT_LOG_LEVEL", "INFO"),
            database_url=os.getenv("OPSPILOT_DATABASE_URL"),
            admin_token=admin_token,
            enable_simulator_controls=enable_controls,
            approver_token=os.getenv("OPSPILOT_APPROVER_TOKEN"),
            approver_actor_id=os.getenv("OPSPILOT_APPROVER_ACTOR_ID"),
            approver_level=os.getenv("OPSPILOT_APPROVER_LEVEL"),
            model_provider=os.getenv("OPSPILOT_MODEL_PROVIDER", "disabled"),
            ollama_model=os.getenv("OPSPILOT_OLLAMA_MODEL"),
            ollama_endpoint=os.getenv(
                "OPSPILOT_OLLAMA_ENDPOINT",
                "http://127.0.0.1:11434/api/chat",
            ),
        )
