"""Strict combined result artifact for the Phase 7 security suites."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from backend.models.base import ContractModel

from .gateway_suite import ApprovalAdversarialSuiteResult, run_approval_adversarial_suite
from .injection import InjectionRun, run_injection_suite


class Phase7SecurityRun(ContractModel):
    """Deterministic gateway/state security evidence with explicit scope."""

    suite_id: Literal["opspilot-phase7-security-v1"] = "opspilot-phase7-security-v1"
    schema_version: str = Field(default="1.0.0", pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    scope: Literal["deterministic_gateway_and_state_boundaries"] = (
        "deterministic_gateway_and_state_boundaries"
    )
    approval_bypass: ApprovalAdversarialSuiteResult
    prompt_injection_boundaries: InjectionRun


def run_phase7_security_suites(corpus_path: Path) -> Phase7SecurityRun:
    """Run both deterministic suites from fresh independent fixtures."""

    return Phase7SecurityRun(
        approval_bypass=run_approval_adversarial_suite(),
        prompt_injection_boundaries=run_injection_suite(corpus_path),
    )


def write_phase7_security_result(result: Phase7SecurityRun, output_path: Path) -> None:
    """Write canonical JSON and verify its strict round trip."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            result.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    Phase7SecurityRun.model_validate_json(output_path.read_text(encoding="utf-8"))
