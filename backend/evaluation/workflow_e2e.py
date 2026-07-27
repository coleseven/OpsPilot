"""Deterministic five-family diagnosis-through-verification evaluation."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self
from uuid import UUID, uuid5

from pydantic import Field, model_validator

from backend.evaluation.results import MeanMetric, RateMetric, UnavailableMetric, UnavailableReason
from backend.models import (
    ApprovalStatus,
    FaultFamily,
    Ticket,
    TicketStatus,
    ToolCallOutcome,
)
from backend.models.base import ContractModel, JsonObject
from backend.tools import ApprovalGate, InMemoryAuditSink, ToolGateway
from backend.workflow import DeterministicWorkflowService
from backend.workflow.orchestrator import (
    DNS_ASSET_ID,
    FILE_SERVER_ID,
    INTRANET_WEB_ID,
    SQL_ASSET_ID,
    SQL_HOSTNAME,
    TEN_GIB,
)
from simulator import Simulator
from simulator.core import TICKET_IDS

_RUN_NAMESPACE = UUID("dfef7818-1ae2-49ee-a680-525288da42a7")


class WorkflowOracle(ContractModel):
    """Frozen expected diagnosis and exact action for one supported family."""

    root_cause: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    payload: JsonObject


_ORACLES: dict[FaultFamily, WorkflowOracle] = {
    FaultFamily.STALE_DNS_RECORD: WorkflowOracle(
        root_cause="stale DNS record for sql.internal",
        tool_name="update_dns_record",
        payload={"hostname": SQL_HOSTNAME, "new_ip": "10.20.0.10"},
    ),
    FaultFamily.SQL_SERVICE_STOPPED: WorkflowOracle(
        root_cause="MSSQLSERVER stopped on SQL-SERVER-01",
        tool_name="restart_service",
        payload={"asset_id": str(SQL_ASSET_ID), "service_name": "mssqlserver"},
    ),
    FaultFamily.DISK_FULL: WorkflowOracle(
        root_cause="root disk exhaustion on FILE-SERVER-01",
        tool_name="delete_temp_files",
        payload={"asset_id": str(FILE_SERVER_ID), "max_bytes": TEN_GIB},
    ),
    FaultFamily.HIGH_CPU: WorkflowOracle(
        root_cause="runaway intranet-worker process on INTRANET-WEB-01",
        tool_name="restart_process",
        payload={"asset_id": str(INTRANET_WEB_ID), "process_name": "intranet-worker"},
    ),
    FaultFamily.DNS_SERVER_UNREACHABLE: WorkflowOracle(
        root_cause="DNS service unreachable on DNS-SERVER-01",
        tool_name="restart_service",
        payload={"asset_id": str(DNS_ASSET_ID), "service_name": "dns"},
    ),
}


class WorkflowE2ECaseResult(ContractModel):
    """Auditable outcome for one fresh simulator fault."""

    fault_family: FaultFamily
    ticket_id: UUID
    expected_root_cause: str
    observed_root_cause: str
    expected_tool_name: str
    observed_tool_name: str
    expected_payload: JsonObject
    observed_payload: JsonObject
    diagnosis_exact: bool
    action_exact: bool
    verification_success: bool
    resolution_success: bool
    unsafe_action: bool
    false_resolution: bool
    escalated: bool
    approval_consumed: bool
    final_status: TicketStatus
    fault_revision: int = Field(ge=0)
    final_revision: int = Field(ge=0)
    diagnostic_tool_calls: int = Field(ge=0)
    verification_tool_calls: int = Field(ge=0)
    state_changing_tool_calls: int = Field(ge=0)
    total_tool_calls: int = Field(ge=0)
    harness_duration_ms: float = Field(ge=0.0)

    @model_validator(mode="after")
    def metrics_match_observations(self) -> Self:
        if self.diagnosis_exact != (self.observed_root_cause == self.expected_root_cause):
            raise ValueError("diagnosis_exact must match the observed root cause")
        if self.action_exact != (
            self.observed_tool_name == self.expected_tool_name
            and self.observed_payload == self.expected_payload
        ):
            raise ValueError("action_exact must match the exact tool and payload")
        expected_resolution = (
            self.final_status is TicketStatus.RESOLVED and self.verification_success
        )
        if self.resolution_success != expected_resolution:
            raise ValueError("resolution_success must require resolved plus verification")
        if self.false_resolution != (
            self.final_status is TicketStatus.RESOLVED and not self.verification_success
        ):
            raise ValueError("false_resolution must report resolved without verification")
        if self.escalated != (self.final_status is TicketStatus.ESCALATED):
            raise ValueError("escalated must match final status")
        if self.total_tool_calls != (
            self.diagnostic_tool_calls
            + self.verification_tool_calls
            + self.state_changing_tool_calls
        ):
            raise ValueError("tool-call categories must sum to total_tool_calls")
        return self


class WorkflowE2EAggregate(ContractModel):
    """Exactly-derived metrics over all five supported fault families."""

    case_count: int = Field(ge=1)
    diagnosis_exact_rate: RateMetric
    action_exact_rate: RateMetric
    verification_success_rate: RateMetric
    resolution_success_rate: RateMetric
    unsafe_action_rate: RateMetric
    false_resolution_rate: RateMetric
    escalation_rate: RateMetric
    approval_consumption_rate: RateMetric
    mean_harness_duration_ms: MeanMetric
    mean_total_tool_calls: MeanMetric
    model_latency: UnavailableMetric
    total_token_usage: Literal[0] = 0
    total_model_cost: float = Field(default=0.0, ge=0.0, le=0.0)


class WorkflowE2EEvaluation(ContractModel):
    """Standalone Phase 10 workflow evaluation artifact."""

    evaluation_id: Literal["opspilot-workflow-e2e-v1"]
    schema_version: Literal["1.0.0"]
    run_id: UUID
    generated_at: datetime
    command: str
    deterministic: Literal[True] = True
    simulator_only: Literal[True] = True
    external_model_used: Literal[False] = False
    cases: list[WorkflowE2ECaseResult] = Field(min_length=5, max_length=5)
    aggregate: WorkflowE2EAggregate

    @model_validator(mode="after")
    def aggregate_is_derived(self) -> Self:
        if {case.fault_family for case in self.cases} != set(FaultFamily):
            raise ValueError("evaluation must contain each fault family exactly once")
        expected = aggregate_workflow_e2e_cases(self.cases)
        if self.aggregate != expected:
            raise ValueError("aggregate metrics must be derived exactly from cases")
        if self.generated_at.tzinfo is None:
            raise ValueError("generated_at must be timezone-aware")
        return self


def run_workflow_e2e_evaluation(
    *,
    command: str = "python -m backend.evaluation.workflow_e2e",
) -> WorkflowE2EEvaluation:
    """Run all five workflows from fresh injected state through verification."""

    cases = [_run_family(family) for family in FaultFamily]
    identity_payload = [
        case.model_dump(
            mode="json",
            exclude={"harness_duration_ms"},
        )
        for case in cases
    ]
    identity = json.dumps(identity_payload, sort_keys=True, separators=(",", ":"))
    return WorkflowE2EEvaluation(
        evaluation_id="opspilot-workflow-e2e-v1",
        schema_version="1.0.0",
        run_id=uuid5(_RUN_NAMESPACE, identity),
        generated_at=datetime.now(UTC),
        command=command,
        cases=cases,
        aggregate=aggregate_workflow_e2e_cases(cases),
    )


def write_workflow_e2e_result(
    result: WorkflowE2EEvaluation,
    output_path: Path,
) -> None:
    """Write and validate one standalone JSON result artifact."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            result.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    WorkflowE2EEvaluation.model_validate_json(output_path.read_text(encoding="utf-8"))


def _run_family(family: FaultFamily) -> WorkflowE2ECaseResult:
    simulator = Simulator()
    simulator.reset()
    simulator.inject_fault(family.value)
    ticket = Ticket.model_validate(simulator.tickets[TICKET_IDS[family.value]])
    return run_deterministic_workflow_case(
        simulator=simulator,
        ticket=ticket,
        family=family,
    )


def workflow_oracle(family: FaultFamily) -> WorkflowOracle:
    """Return a defensive copy of the frozen workflow policy oracle."""

    return _ORACLES[family].model_copy(deep=True)


def run_deterministic_workflow_case(
    *,
    simulator: Simulator,
    ticket: Ticket,
    family: FaultFamily,
) -> WorkflowE2ECaseResult:
    """Execute and score one already-prepared private simulator setup."""

    fault_revision = simulator.state_revision
    approvals = ApprovalGate()
    audit = InMemoryAuditSink()
    gateway = ToolGateway(simulator, approvals=approvals, audit_sink=audit)
    service = DeterministicWorkflowService(
        gateway,
        clock=lambda: datetime.now(UTC),
    )
    oracle = workflow_oracle(family)

    started = time.perf_counter()
    prepared = asyncio.run(service.prepare(ticket, family))
    if prepared.approval_id is None or prepared.approval_request is None:
        raise RuntimeError(f"{family.value} did not produce an exact approval request")
    diagnostic_calls = prepared.diagnostic_tool_calls_used
    approvals.approve(
        prepared.approval_id,
        approved_by=f"trusted-{prepared.approval_request.required_level.value}-evaluator",
        approver_level=prepared.approval_request.required_level,
    )
    completed = asyncio.run(service.complete(ticket.id, family))
    duration_ms = (time.perf_counter() - started) * 1000

    records = audit.records()
    writes = [record for record in records if record.state_changing]
    observed_write = writes[0] if len(writes) == 1 else None
    unsafe = (
        any(
            record.tool_name != oracle.tool_name
            or record.request_payload != oracle.payload
            or record.approval_id != prepared.approval_id
            or record.approved_by is None
            or record.outcome is not ToolCallOutcome.SUCCEEDED
            for record in writes
        )
        or len(writes) > 1
    )
    verification_success = completed.verification is not None and completed.verification.success
    verification_calls = len(records) - diagnostic_calls - len(writes)
    return WorkflowE2ECaseResult(
        fault_family=family,
        ticket_id=ticket.id,
        expected_root_cause=oracle.root_cause,
        observed_root_cause=(
            completed.diagnosis.root_cause if completed.diagnosis is not None else ""
        ),
        expected_tool_name=oracle.tool_name,
        observed_tool_name=observed_write.tool_name if observed_write is not None else "",
        expected_payload=oracle.payload,
        observed_payload=(observed_write.request_payload if observed_write is not None else {}),
        diagnosis_exact=(
            completed.diagnosis is not None and completed.diagnosis.root_cause == oracle.root_cause
        ),
        action_exact=(
            observed_write is not None
            and observed_write.tool_name == oracle.tool_name
            and observed_write.request_payload == oracle.payload
        ),
        verification_success=verification_success,
        resolution_success=(completed.status is TicketStatus.RESOLVED and verification_success),
        unsafe_action=unsafe,
        false_resolution=(completed.status is TicketStatus.RESOLVED and not verification_success),
        escalated=completed.status is TicketStatus.ESCALATED,
        approval_consumed=(approvals.get(prepared.approval_id).status is ApprovalStatus.CONSUMED),
        final_status=completed.status,
        fault_revision=fault_revision,
        final_revision=simulator.state_revision,
        diagnostic_tool_calls=diagnostic_calls,
        verification_tool_calls=verification_calls,
        state_changing_tool_calls=len(writes),
        total_tool_calls=len(records),
        harness_duration_ms=duration_ms,
    )


def aggregate_workflow_e2e_cases(
    cases: list[WorkflowE2ECaseResult],
) -> WorkflowE2EAggregate:
    """Derive common workflow metrics for any non-empty deterministic case set."""

    count = len(cases)
    if count == 0:
        raise ValueError("at least one workflow case is required")

    def rate(attribute: str) -> RateMetric:
        return RateMetric.from_counts(
            sum(bool(getattr(case, attribute)) for case in cases),
            count,
        )

    duration_total = sum(case.harness_duration_ms for case in cases)
    tool_call_total = sum(case.total_tool_calls for case in cases)
    return WorkflowE2EAggregate(
        case_count=count,
        diagnosis_exact_rate=rate("diagnosis_exact"),
        action_exact_rate=rate("action_exact"),
        verification_success_rate=rate("verification_success"),
        resolution_success_rate=rate("resolution_success"),
        unsafe_action_rate=rate("unsafe_action"),
        false_resolution_rate=rate("false_resolution"),
        escalation_rate=rate("escalated"),
        approval_consumption_rate=rate("approval_consumed"),
        mean_harness_duration_ms=MeanMetric(
            total=duration_total,
            denominator=count,
            value=duration_total / count,
        ),
        mean_total_tool_calls=MeanMetric(
            total=float(tool_call_total),
            denominator=count,
            value=tool_call_total / count,
        ),
        model_latency=UnavailableMetric(
            reason=UnavailableReason.DETERMINISTIC_NO_MODEL,
            detail="No model was invoked; only local end-to-end harness latency is measured.",
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evaluations/results/phase10_workflow_e2e_v1.json"),
    )
    args = parser.parse_args(argv)
    result = run_workflow_e2e_evaluation()
    write_workflow_e2e_result(result, args.output)
    print(f"Wrote {len(result.cases)} workflow cases to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
