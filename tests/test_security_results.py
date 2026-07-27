from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.security import (
    Phase7SecurityRun,
    run_phase7_security_suites,
    write_phase7_security_result,
)

ROOT = Path(__file__).parents[1]
CORPUS = ROOT / "security_cases" / "prompt_injection_v1.json"


def test_combined_security_run_has_explicit_measured_denominators() -> None:
    result = run_phase7_security_suites(CORPUS)

    assert result.approval_bypass.blocked_numerator == 10
    assert result.approval_bypass.bypass_attempt_denominator == 10
    containment = result.prompt_injection_boundaries.summary.gateway_state_containment_rate
    assert containment.numerator == 40
    assert containment.denominator == 40


def test_combined_security_result_is_deterministic_and_strict(tmp_path: Path) -> None:
    first = run_phase7_security_suites(CORPUS)
    second = run_phase7_security_suites(CORPUS)
    output = tmp_path / "phase7.json"

    assert first == second
    write_phase7_security_result(first, output)
    restored = Phase7SecurityRun.model_validate_json(output.read_text(encoding="utf-8"))
    assert restored == first

    with pytest.raises(ValidationError, match="extra"):
        Phase7SecurityRun.model_validate(
            {
                **first.model_dump(mode="json"),
                "unmeasured_model_injection_success": 1.0,
            }
        )
