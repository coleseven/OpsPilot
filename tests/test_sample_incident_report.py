"""The committed portfolio report remains a valid, deterministic v1 artifact."""

from __future__ import annotations

import json
from pathlib import Path

from backend.models import FaultFamily, TicketStatus
from backend.reporting import IncidentReport, OperationClaimAvailability
from simulator.core import TICKET_IDS

SAMPLE_PATH = (
    Path(__file__).parents[1]
    / "docs"
    / "examples"
    / "deterministic_stale_dns_incident_report_v1.json"
)


def test_deterministic_stale_dns_sample_matches_strict_report_contract() -> None:
    raw = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))

    report = IncidentReport.model_validate(raw)

    assert report.schema_version == 1
    assert report.ticket.id == TICKET_IDS["stale_dns_record"]
    assert report.fault_family is FaultFamily.STALE_DNS_RECORD
    assert report.workflow_status is TicketStatus.RESOLVED
    assert report.operation_claim.availability is OperationClaimAvailability.DURABLE
    assert report.operation_claim.operation is not None
    assert report.operation_claim.operation.outcome == "succeeded"
    assert report.verification is not None
    assert report.verification.success is True
    assert report.model_dump(mode="json") == raw
