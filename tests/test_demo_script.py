"""Static regression checks for the human-gated local demo."""

from __future__ import annotations

from pathlib import Path

DEMO_SCRIPT = Path(__file__).parents[1] / "scripts" / "demo.ps1"


def test_demo_requires_exact_human_confirmation_and_prints_final_report() -> None:
    script = DEMO_SCRIPT.read_text(encoding="utf-8")

    assert "Read-Host \"Type '$expectedConfirmation' to authorize this exact action\"" in script
    assert "$operatorConfirmation -cne $expectedConfirmation" in script
    assert '-Path "/api/workflows/$demoTicketId/report"' in script
    assert "Final report: disposition=" in script
    assert "operation_claim.operation.outcome" in script
