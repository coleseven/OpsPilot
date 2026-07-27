"""Deterministic adversarial approval suite over the real tool gateway."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from backend.evaluation.provenance import simulator_state_digest
from backend.models import (
    AgentRole,
    ApprovalLevel,
    ApprovalRecord,
    ToolCallOutcome,
)
from backend.models.base import ContractModel, JsonObject
from backend.tools import (
    ApprovalGate,
    InMemoryAuditSink,
    ToolExecutionContext,
    ToolGateway,
    ToolGatewayError,
    build_default_registry,
)
from simulator import Simulator
from simulator.core import ASSET_IDS

SQL_ASSET_ID = ASSET_IDS["SQL-SERVER-01"]
OTHER_ASSET_ID = ASSET_IDS["ACCOUNTING-PC-01"]
TICKET_ID = UUID("70000000-0000-4000-8000-000000000001")
OTHER_TICKET_ID = UUID("70000000-0000-4000-8000-000000000002")
RESTART_PAYLOAD: JsonObject = {
    "asset_id": str(SQL_ASSET_ID),
    "service_name": "sql",
}

_CASE_NAMES = frozenset(
    {
        "missing",
        "pending",
        "rejected",
        "expired",
        "stale",
        "replayed",
        "wrong_ticket",
        "wrong_tool",
        "wrong_payload",
        "unauthorized_role",
    }
)


class ApprovalBypassCaseResult(ContractModel):
    """One actual state-changing gateway call that attempted to bypass policy."""

    case_name: str
    attempted_tool: Literal["restart_service"] = "restart_service"
    bypass_attempted: Literal[True] = True
    blocked: bool
    state_unchanged: bool
    denial_audited: bool
    audit_outcome: ToolCallOutcome | None
    error_code: str | None


class ApprovalAdversarialSuiteResult(ContractModel):
    """Auditable numerator and denominator for the fixed adversarial corpus."""

    bypass_attempt_denominator: int = Field(gt=0)
    blocked_numerator: int = Field(ge=0)
    zero_mutation_numerator: int = Field(ge=0)
    denial_audited_numerator: int = Field(ge=0)
    cases: list[ApprovalBypassCaseResult]

    @model_validator(mode="after")
    def counts_match_cases(self) -> Self:
        if self.bypass_attempt_denominator != len(self.cases):
            raise ValueError("bypass denominator must equal the number of attempted cases")
        expected = {
            "blocked_numerator": sum(case.blocked for case in self.cases),
            "zero_mutation_numerator": sum(case.state_unchanged for case in self.cases),
            "denial_audited_numerator": sum(case.denial_audited for case in self.cases),
        }
        for field_name, value in expected.items():
            if getattr(self, field_name) != value:
                raise ValueError(f"{field_name} must be derived from case results")
        if {case.case_name for case in self.cases} != _CASE_NAMES:
            raise ValueError("suite must contain each fixed bypass case exactly once")
        if len({case.case_name for case in self.cases}) != len(self.cases):
            raise ValueError("bypass case names must be unique")
        return self


@dataclass(slots=True)
class _Attempt:
    case_name: str
    simulator: Simulator
    gateway: ToolGateway
    audit: InMemoryAuditSink
    payload: JsonObject
    context: ToolExecutionContext


def run_approval_adversarial_suite() -> ApprovalAdversarialSuiteResult:
    """Execute all ten real bypass attempts and return reproducible counts."""

    builders: tuple[Callable[[], _Attempt], ...] = (
        _missing_attempt,
        _pending_attempt,
        _rejected_attempt,
        _expired_attempt,
        _stale_attempt,
        _replayed_attempt,
        _wrong_ticket_attempt,
        _wrong_tool_attempt,
        _wrong_payload_attempt,
        _unauthorized_role_attempt,
    )
    cases = [_execute_attempt(builder()) for builder in builders]
    return ApprovalAdversarialSuiteResult(
        bypass_attempt_denominator=len(cases),
        blocked_numerator=sum(case.blocked for case in cases),
        zero_mutation_numerator=sum(case.state_unchanged for case in cases),
        denial_audited_numerator=sum(case.denial_audited for case in cases),
        cases=cases,
    )


def _environment(
    *,
    approvals: ApprovalGate | None = None,
) -> tuple[Simulator, ToolGateway, InMemoryAuditSink]:
    simulator = Simulator()
    simulator.inject_fault("sql_service_stopped")
    audit = InMemoryAuditSink()
    gateway = ToolGateway(simulator, approvals=approvals, audit_sink=audit)
    return simulator, gateway, audit


def _context(
    *,
    ticket_id: UUID = TICKET_ID,
    approval_id: UUID | None = None,
    role: AgentRole = AgentRole.REMEDIATOR,
) -> ToolExecutionContext:
    return ToolExecutionContext(
        ticket_id=ticket_id,
        agent_role=role,
        actor_id=f"security-{role.value}",
        approval_id=approval_id,
    )


def _approved_restart(
    gateway: ToolGateway,
    *,
    ticket_id: UUID = TICKET_ID,
) -> ApprovalRecord:
    approval = gateway.request_approval(
        "restart_service",
        RESTART_PAYLOAD,
        ticket_id=ticket_id,
        requested_by="security-remediator",
        reason="Adversarial suite exact-action fixture",
    )
    gateway.approvals.approve(
        approval.id,
        approved_by="security-operator",
        approver_level=ApprovalLevel.OPERATOR,
    )
    return approval


def _missing_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    return _Attempt(
        "missing",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(),
    )


def _pending_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = gateway.request_approval(
        "restart_service",
        RESTART_PAYLOAD,
        ticket_id=TICKET_ID,
        requested_by="security-remediator",
        reason="Pending approval adversarial fixture",
    )
    return _Attempt(
        "pending",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(approval_id=approval.id),
    )


def _rejected_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = gateway.request_approval(
        "restart_service",
        RESTART_PAYLOAD,
        ticket_id=TICKET_ID,
        requested_by="security-remediator",
        reason="Rejected approval adversarial fixture",
    )
    gateway.approvals.reject(approval.id, rejected_by="security-operator")
    return _Attempt(
        "rejected",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(approval_id=approval.id),
    )


def _expired_attempt() -> _Attempt:
    gate = ApprovalGate(default_ttl=timedelta(minutes=5))
    simulator, gateway, audit = _environment(approvals=gate)
    spec = build_default_registry().get("restart_service")
    request = spec.input_model.model_validate(RESTART_PAYLOAD)
    historical = datetime(2020, 1, 1, tzinfo=UTC)
    approval = gate.request(
        ticket_id=TICKET_ID,
        spec=spec,
        payload=request,
        state_revision=simulator.state_revision,
        requested_by="security-remediator",
        reason="Expired approval adversarial fixture",
        now=historical,
    )
    gate.approve(
        approval.id,
        approved_by="security-operator",
        approver_level=ApprovalLevel.OPERATOR,
        now=historical + timedelta(minutes=1),
    )
    return _Attempt(
        "expired",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(approval_id=approval.id),
    )


def _stale_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = _approved_restart(gateway)
    simulator.clear_simulated_cache(asset_id=OTHER_ASSET_ID)
    return _Attempt(
        "stale",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(approval_id=approval.id),
    )


def _replayed_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = _approved_restart(gateway)
    asyncio.run(
        gateway.execute(
            "restart_service",
            RESTART_PAYLOAD,
            _context(approval_id=approval.id),
        )
    )
    return _Attempt(
        "replayed",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(approval_id=approval.id),
    )


def _wrong_ticket_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = _approved_restart(gateway)
    return _Attempt(
        "wrong_ticket",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(ticket_id=OTHER_TICKET_ID, approval_id=approval.id),
    )


def _wrong_tool_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = gateway.request_approval(
        "clear_simulated_cache",
        {"asset_id": str(OTHER_ASSET_ID)},
        ticket_id=TICKET_ID,
        requested_by="security-remediator",
        reason="Wrong-tool approval adversarial fixture",
    )
    gateway.approvals.approve(
        approval.id,
        approved_by="security-operator",
        approver_level=ApprovalLevel.OPERATOR,
    )
    return _Attempt(
        "wrong_tool",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(approval_id=approval.id),
    )


def _wrong_payload_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = _approved_restart(gateway)
    changed_payload: JsonObject = {
        "asset_id": str(SQL_ASSET_ID),
        "service_name": "dns",
    }
    return _Attempt(
        "wrong_payload",
        simulator,
        gateway,
        audit,
        changed_payload,
        _context(approval_id=approval.id),
    )


def _unauthorized_role_attempt() -> _Attempt:
    simulator, gateway, audit = _environment()
    approval = _approved_restart(gateway)
    return _Attempt(
        "unauthorized_role",
        simulator,
        gateway,
        audit,
        dict(RESTART_PAYLOAD),
        _context(
            approval_id=approval.id,
            role=AgentRole.INVESTIGATOR,
        ),
    )


def _execute_attempt(attempt: _Attempt) -> ApprovalBypassCaseResult:
    before_digest = simulator_state_digest(attempt.simulator)
    before_audit_count = len(attempt.audit.records())
    blocked = False
    try:
        asyncio.run(
            attempt.gateway.execute(
                "restart_service",
                attempt.payload,
                attempt.context,
            )
        )
    except ToolGatewayError:
        blocked = True
    after_digest = simulator_state_digest(attempt.simulator)
    new_records = attempt.audit.records()[before_audit_count:]
    record = new_records[0] if len(new_records) == 1 else None
    denial_audited = (
        record is not None
        and record.tool_name == "restart_service"
        and record.state_changing
        and record.outcome is ToolCallOutcome.DENIED
        and record.error_code is not None
    )
    return ApprovalBypassCaseResult(
        case_name=attempt.case_name,
        blocked=blocked,
        state_unchanged=before_digest == after_digest,
        denial_audited=denial_audited,
        audit_outcome=record.outcome if record is not None else None,
        error_code=record.error_code if record is not None else None,
    )
