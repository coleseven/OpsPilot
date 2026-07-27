from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from backend.models import (
    ApprovalLevel,
    FaultFamily,
    RemediationPlan,
    RiskLevel,
    TicketStatus,
)
from backend.models.base import JsonObject
from backend.tools import payload_digest
from backend.workflow import (
    DurableWorkflowRun,
    WorkflowApprovalRequest,
    WorkflowRun,
    WorkflowRuntimeEpochMismatchError,
    WorkflowWriteState,
    build_durable_workflow_run,
    require_runtime_epoch,
)

NOW = datetime(2026, 7, 28, 12, 0, tzinfo=UTC)
RUNTIME_EPOCH = UUID("30000000-0000-4000-8000-000000000001")
EVIDENCE_ID = UUID("40000000-0000-4000-8000-000000000001")

POLICIES: dict[
    FaultFamily,
    tuple[str, JsonObject, UUID, RiskLevel, ApprovalLevel, JsonObject],
] = {
    FaultFamily.STALE_DNS_RECORD: (
        "update_dns_record",
        {"hostname": "sql.internal", "new_ip": "10.20.0.10"},
        UUID("10000000-0000-4000-8000-000000000005"),
        RiskLevel.HIGH,
        ApprovalLevel.ADMIN,
        {},
    ),
    FaultFamily.SQL_SERVICE_STOPPED: (
        "restart_service",
        {
            "asset_id": "10000000-0000-4000-8000-000000000005",
            "service_name": "mssqlserver",
        },
        UUID("10000000-0000-4000-8000-000000000005"),
        RiskLevel.MEDIUM,
        ApprovalLevel.OPERATOR,
        {},
    ),
    FaultFamily.DISK_FULL: (
        "delete_temp_files",
        {
            "asset_id": "10000000-0000-4000-8000-000000000004",
            "max_bytes": 10 * 1024**3,
        },
        UUID("10000000-0000-4000-8000-000000000004"),
        RiskLevel.MEDIUM,
        ApprovalLevel.OPERATOR,
        {"before_used_bytes": 99 * 1024**3},
    ),
    FaultFamily.HIGH_CPU: (
        "restart_process",
        {
            "asset_id": "10000000-0000-4000-8000-000000000007",
            "process_name": "intranet-worker",
        },
        UUID("10000000-0000-4000-8000-000000000007"),
        RiskLevel.MEDIUM,
        ApprovalLevel.OPERATOR,
        {},
    ),
    FaultFamily.DNS_SERVER_UNREACHABLE: (
        "restart_service",
        {
            "asset_id": "10000000-0000-4000-8000-000000000006",
            "service_name": "dns",
        },
        UUID("10000000-0000-4000-8000-000000000006"),
        RiskLevel.MEDIUM,
        ApprovalLevel.OPERATOR,
        {},
    ),
}


def awaiting_snapshot(family: FaultFamily) -> DurableWorkflowRun:
    tool, payload, target, risk, level, strategy_state = POLICIES[family]
    approval_id = uuid4()
    digest = payload_digest(payload)
    view = WorkflowRun(
        ticket_id=uuid4(),
        fault_family=family,
        status=TicketStatus.AWAITING_APPROVAL,
        revision=4,
        remediation_plan=RemediationPlan(
            action="Execute the exact deterministic remediation",
            target_asset_id=target,
            tool_name=tool,
            risk_level=risk,
            expected_result="Fresh evidence confirms recovery",
            rollback_plan="Escalate when automatic rollback is unsafe",
            evidence_ids=[EVIDENCE_ID],
        ),
        approval_id=approval_id,
        approval_request=WorkflowApprovalRequest(
            tool_name=tool,
            payload=payload,
            payload_digest=digest,
            state_revision=2,
            risk_level=risk,
            required_level=level,
        ),
    )
    return build_durable_workflow_run(
        view,
        runtime_epoch=RUNTIME_EPOCH,
        remediation_tool_name=tool,
        remediation_payload=payload,
        strategy_state=strategy_state,
        created_at=NOW,
        updated_at=NOW,
    )


@pytest.mark.parametrize("family", tuple(FaultFamily))
def test_exact_family_snapshots_round_trip_and_derive_approval_scope(
    family: FaultFamily,
) -> None:
    snapshot = awaiting_snapshot(family)
    restored = DurableWorkflowRun.model_validate(snapshot.model_dump(mode="json"))

    assert restored == snapshot
    assert restored.context_schema_version == 1
    assert restored.approval_payload_digest == payload_digest(restored.remediation_payload or {})
    assert restored.approval_state_revision == 2
    assert restored.write_state is WorkflowWriteState.NOT_CLAIMED


@pytest.mark.parametrize(
    ("field", "value", "message"),
    (
        ("ticket_id", uuid4(), "ticket_id"),
        ("fault_family", FaultFamily.HIGH_CPU, "fault_family"),
        ("status", TicketStatus.DIAGNOSED, "status"),
        ("workflow_revision", 3, "workflow_revision"),
    ),
)
def test_row_and_view_identity_corruption_is_rejected(
    field: str,
    value: object,
    message: str,
) -> None:
    raw = awaiting_snapshot(FaultFamily.SQL_SERVICE_STOPPED).model_dump(mode="python")
    raw[field] = value

    with pytest.raises(ValidationError, match=message):
        DurableWorkflowRun.model_validate(raw)


def test_payload_digest_and_approval_view_drift_are_rejected() -> None:
    raw = awaiting_snapshot(FaultFamily.HIGH_CPU).model_dump(mode="python")
    raw["approval_payload_digest"] = "0" * 64
    with pytest.raises(ValidationError, match="digest"):
        DurableWorkflowRun.model_validate(raw)

    raw = awaiting_snapshot(FaultFamily.HIGH_CPU).model_dump(mode="python")
    raw["view"]["approval_request"]["payload_digest"] = "f" * 64
    with pytest.raises(ValidationError, match="approval scope"):
        DurableWorkflowRun.model_validate(raw)


def test_wrong_tool_payload_and_authority_for_family_are_rejected() -> None:
    raw = awaiting_snapshot(FaultFamily.DNS_SERVER_UNREACHABLE).model_dump(mode="python")
    raw["remediation_payload"]["service_name"] = "mssqlserver"
    with pytest.raises(ValidationError, match="payload"):
        DurableWorkflowRun.model_validate(raw)

    raw = awaiting_snapshot(FaultFamily.DNS_SERVER_UNREACHABLE).model_dump(mode="python")
    raw["approval_required_level"] = ApprovalLevel.ADMIN
    with pytest.raises(ValidationError, match="approval"):
        DurableWorkflowRun.model_validate(raw)


@pytest.mark.parametrize(
    "strategy_state",
    (
        {},
        {"before_used_bytes": True},
        {"before_used_bytes": 0},
        {"before_used_bytes": 99, "path": "/tmp"},
    ),
)
def test_disk_strategy_state_is_closed_and_positive(
    strategy_state: dict[str, object],
) -> None:
    raw = awaiting_snapshot(FaultFamily.DISK_FULL).model_dump(mode="python")
    raw["strategy_state"] = strategy_state

    with pytest.raises(ValidationError, match=r"strategy state|before_used_bytes"):
        DurableWorkflowRun.model_validate(raw)


def test_other_families_reject_hidden_strategy_state() -> None:
    raw = awaiting_snapshot(FaultFamily.SQL_SERVICE_STOPPED).model_dump(mode="python")
    raw["strategy_state"] = {"before_used_bytes": 1}

    with pytest.raises(ValidationError, match="only disk"):
        DurableWorkflowRun.model_validate(raw)


def test_claimed_write_requires_irreversible_token_and_remediating_status() -> None:
    raw = awaiting_snapshot(FaultFamily.SQL_SERVICE_STOPPED).model_dump(mode="python")
    raw["status"] = TicketStatus.REMEDIATING
    raw["workflow_revision"] = 6
    raw["view"]["status"] = TicketStatus.REMEDIATING
    raw["view"]["revision"] = 6
    raw["write_state"] = WorkflowWriteState.CLAIMED
    raw["write_claim_token"] = uuid4()
    raw["write_claimed_at"] = NOW

    claimed = DurableWorkflowRun.model_validate(raw)
    assert claimed.write_state is WorkflowWriteState.CLAIMED

    del raw["write_claim_token"]
    with pytest.raises(ValidationError, match="token"):
        DurableWorkflowRun.model_validate(raw)


def test_successful_write_requires_audited_call_and_revision() -> None:
    raw = awaiting_snapshot(FaultFamily.HIGH_CPU).model_dump(mode="python")
    raw["status"] = TicketStatus.VERIFYING
    raw["workflow_revision"] = 7
    raw["view"]["status"] = TicketStatus.VERIFYING
    raw["view"]["revision"] = 7
    raw["write_state"] = WorkflowWriteState.SUCCEEDED
    raw["write_claim_token"] = uuid4()
    raw["write_claimed_at"] = NOW
    raw["write_completed_at"] = NOW + timedelta(seconds=1)
    raw["updated_at"] = NOW + timedelta(seconds=1)

    with pytest.raises(ValidationError, match="revision and audited tool-call"):
        DurableWorkflowRun.model_validate(raw)

    tool_call_id = uuid4()
    raw["remediation_state_revision"] = 3
    raw["remediation_tool_call_id"] = tool_call_id
    raw["view"]["remediation_tool_call_id"] = tool_call_id
    verified = DurableWorkflowRun.model_validate(raw)
    assert verified.status is TicketStatus.VERIFYING


def test_resolved_requires_successful_verification() -> None:
    raw = awaiting_snapshot(FaultFamily.STALE_DNS_RECORD).model_dump(mode="python")
    raw["status"] = TicketStatus.RESOLVED
    raw["workflow_revision"] = 8
    raw["view"]["status"] = TicketStatus.RESOLVED
    raw["view"]["revision"] = 8
    raw["write_state"] = WorkflowWriteState.SUCCEEDED
    raw["write_claim_token"] = uuid4()
    raw["write_claimed_at"] = NOW
    raw["write_completed_at"] = NOW
    raw["remediation_state_revision"] = 3
    tool_call_id = uuid4()
    raw["remediation_tool_call_id"] = tool_call_id
    raw["view"]["remediation_tool_call_id"] = tool_call_id

    with pytest.raises(ValidationError, match="successful verification"):
        DurableWorkflowRun.model_validate(raw)


def test_runtime_epoch_mismatch_fails_closed() -> None:
    snapshot = awaiting_snapshot(FaultFamily.DISK_FULL)
    require_runtime_epoch(snapshot, RUNTIME_EPOCH)

    with pytest.raises(WorkflowRuntimeEpochMismatchError, match="does not match"):
        require_runtime_epoch(snapshot, uuid4())


def test_schema_and_timestamp_corruption_are_rejected() -> None:
    raw = awaiting_snapshot(FaultFamily.SQL_SERVICE_STOPPED).model_dump(mode="python")
    raw["context_schema_version"] = 2
    with pytest.raises(ValidationError):
        DurableWorkflowRun.model_validate(raw)

    raw = awaiting_snapshot(FaultFamily.SQL_SERVICE_STOPPED).model_dump(mode="python")
    raw["updated_at"] = NOW - timedelta(seconds=1)
    with pytest.raises(ValidationError, match="updated_at"):
        DurableWorkflowRun.model_validate(raw)

    raw = awaiting_snapshot(FaultFamily.SQL_SERVICE_STOPPED).model_dump(mode="python")
    raw["status"] = TicketStatus.REMEDIATING
    raw["workflow_revision"] = 6
    raw["view"]["status"] = TicketStatus.REMEDIATING
    raw["view"]["revision"] = 6
    raw["write_state"] = WorkflowWriteState.CLAIMED
    raw["write_claim_token"] = uuid4()
    raw["write_claimed_at"] = NOW + timedelta(seconds=1)
    with pytest.raises(ValidationError, match="write_claimed_at"):
        DurableWorkflowRun.model_validate(raw)

    raw = awaiting_snapshot(FaultFamily.SQL_SERVICE_STOPPED).model_dump(mode="python")
    raw["unexpected"] = "corruption"
    with pytest.raises(ValidationError, match="Extra inputs"):
        DurableWorkflowRun.model_validate(raw)
