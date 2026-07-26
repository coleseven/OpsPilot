"""Application settings and environment management."""

from __future__ import annotations

import os
import secrets
from typing import Self

from pydantic import Field, SecretStr, field_validator, model_validator

from backend.models.base import ContractModel
from backend.models.enums import ApprovalLevel


class Settings(ContractModel):
    """Runtime settings for the OpsPilot application."""

    app_name: str = "OpsPilot API"
    version: str = "0.5.0"
    database_url: str | None = Field(default=None, min_length=1)
    admin_token: str | None = Field(default=None, min_length=16)
    enable_simulator_controls: bool = Field(default=False)
    approver_token: SecretStr | None = Field(default=None, min_length=16)
    approver_actor_id: str | None = Field(default=None, min_length=1)
    approver_level: ApprovalLevel | None = None

    @field_validator(
        "admin_token",
        "approver_token",
        "approver_actor_id",
        "approver_level",
        mode="before",
    )
    @classmethod
    def _empty_optional_value_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def _validate_controls(self) -> Self:
        if not self.admin_token and self.enable_simulator_controls:
            object.__setattr__(self, "enable_simulator_controls", False)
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
        return self

    def verify_admin_token(self, provided_token: str | None) -> bool:
        """Perform a constant-time comparison of the provided token with the configured token."""
        if not self.admin_token or not provided_token:
            return False
        return secrets.compare_digest(self.admin_token, provided_token)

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
            enable_controls = bool(admin_token)

        return cls(
            database_url=os.getenv("OPSPILOT_DATABASE_URL"),
            admin_token=admin_token,
            enable_simulator_controls=enable_controls,
            approver_token=os.getenv("OPSPILOT_APPROVER_TOKEN"),
            approver_actor_id=os.getenv("OPSPILOT_APPROVER_ACTOR_ID"),
            approver_level=os.getenv("OPSPILOT_APPROVER_LEVEL"),
        )
