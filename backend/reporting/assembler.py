"""Cross-validate workflow artifacts and assemble final incident reports."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from backend.models import (
    AgentRole,
    ApprovalRecord,
    ApprovalStatus,
    Ticket,
    TicketStatus,
    ToolCallOutcome,
    ToolCallRecord,
)
from backend.tools.approval import payload_digest
from backend.workflow import DurableWorkflowReportContext, WorkflowRun

from .contracts import (
    IncidentAuditReferences,
    IncidentOperationClaim,
    IncidentOutcome,
    IncidentReport,
    IncidentReportDisposition,
    IncidentReportRemediation,
    IncidentTicketDetails,
    OperationClaimAvailability,
)


class IncidentReportIntegrityError(ValueError):
    """Raised when trusted artifacts are missing, contradictory, or cross-ticket."""


class IncidentTransition(Protocol):
    """Minimum transition artifact required by report assembly."""

    @property
    def ticket_id(self) -> UUID: ...

    @property
    def old_status(self) -> TicketStatus: ...

    @property
    def new_status(self) -> TicketStatus: ...

    @property
    def revision(self) -> int: ...

    @property
    def timestamp(self) -> datetime: ...


def assemble_incident_report(
    *,
    ticket: Ticket,
    run: WorkflowRun,
    approval: ApprovalRecord | None,
    transitions: Sequence[IncidentTransition],
    tool_calls: Sequence[ToolCallRecord],
    generated_at: datetime,
    durable_context: DurableWorkflowReportContext | None = None,
) -> IncidentReport:
    """Build one report only after all source artifacts agree."""

    try:
        return _assemble(
            ticket=ticket,
            run=run,
            approval=approval,
            transitions=transitions,
            tool_calls=tool_calls,
            generated_at=generated_at,
            durable_context=durable_context,
        )
    except (TypeError, ValueError) as exc:
        if isinstance(exc, IncidentReportIntegrityError):
            raise
        raise IncidentReportIntegrityError(str(exc)) from exc


def _assemble(
    *,
    ticket: Ticket,
    run: WorkflowRun,
    approval: ApprovalRecord | None,
    transitions: Sequence[IncidentTransition],
    tool_calls: Sequence[ToolCallRecord],
    generated_at: datetime,
    durable_context: DurableWorkflowReportContext | None,
) -> IncidentReport:
    if run.ticket_id != ticket.id:
        raise IncidentReportIntegrityError("workflow belongs to another ticket")
    if durable_context is not None and durable_context.run.view != run:
        raise IncidentReportIntegrityError("durable report context does not match workflow view")
    if run.status not in {TicketStatus.RESOLVED, TicketStatus.ESCALATED, TicketStatus.FAILED}:
        raise IncidentReportIntegrityError("workflow has not reached a terminal state")
    if not transitions:
        raise IncidentReportIntegrityError("terminal workflow has no transition audit")
    if any(item.ticket_id != ticket.id for item in transitions):
        raise IncidentReportIntegrityError("transition audit contains another ticket")
    transition_revisions = [item.revision for item in transitions]
    if transition_revisions != list(range(1, run.revision + 1)):
        raise IncidentReportIntegrityError("transition audit is incomplete or out of order")
    expected_old_status = TicketStatus.NEW
    for transition in transitions:
        if transition.old_status is not expected_old_status:
            raise IncidentReportIntegrityError(
                "transition audit contains a discontinuous state edge"
            )
        expected_old_status = transition.new_status
    terminal_transition = transitions[-1]
    if terminal_transition.new_status is not run.status:
        raise IncidentReportIntegrityError("terminal transition does not match workflow status")

    calls = list(tool_calls)
    if any(item.ticket_id != ticket.id for item in calls):
        raise IncidentReportIntegrityError("tool audit contains another ticket")
    call_by_id = {item.id: item for item in calls}
    if len(call_by_id) != len(calls):
        raise IncidentReportIntegrityError("tool audit contains duplicate identifiers")

    for item in run.evidence:
        call = call_by_id.get(item.tool_call_id)
        if call is None:
            raise IncidentReportIntegrityError("evidence references an absent tool call")
        if (
            call.state_changing
            or call.tool_name != item.source_tool
            or call.agent_role is not item.collected_by
        ):
            raise IncidentReportIntegrityError("evidence does not match its diagnostic tool call")
    evidence_by_id = {item.id: item for item in run.evidence}
    if run.diagnosis is not None and any(
        evidence_by_id[evidence_id].collected_by is not AgentRole.INVESTIGATOR
        for evidence_id in run.diagnosis.evidence_ids
        if evidence_id in evidence_by_id
    ):
        raise IncidentReportIntegrityError("diagnosis cites non-investigator evidence")
    if run.verification is not None:
        verification_evidence = [
            evidence_by_id[evidence_id]
            for evidence_id in run.verification.evidence_ids
            if evidence_id in evidence_by_id
        ]
        if len(verification_evidence) != len(run.verification.evidence_ids) or any(
            item.collected_by is not AgentRole.VERIFIER for item in verification_evidence
        ):
            raise IncidentReportIntegrityError("verification does not cite verifier evidence")
        verification_revisions = {item.simulator_revision for item in verification_evidence}
        if len(verification_revisions) != 1:
            raise IncidentReportIntegrityError("verification evidence is not revision-coherent")

    mutation_calls = [item for item in calls if item.state_changing]
    if len(mutation_calls) > 1:
        raise IncidentReportIntegrityError("report cannot contain multiple remediation attempts")
    mutation = mutation_calls[0] if mutation_calls else None
    if run.remediation_tool_call_id is not None and mutation is None:
        raise IncidentReportIntegrityError("workflow remediation audit record is absent")
    if (
        run.remediation_tool_call_id is not None
        and mutation is not None
        and mutation.id != run.remediation_tool_call_id
    ):
        raise IncidentReportIntegrityError("workflow references another remediation tool call")
    if run.status is TicketStatus.RESOLVED and run.remediation_tool_call_id is None:
        raise IncidentReportIntegrityError("resolved workflow lacks a remediation reference")

    remediation: IncidentReportRemediation | None = None
    if run.remediation_plan is not None:
        if run.approval_request is None:
            raise IncidentReportIntegrityError("remediation plan has no exact approval request")
        remediation = IncidentReportRemediation(
            plan=run.remediation_plan,
            approved_payload=run.approval_request.payload,
            tool_call=mutation,
        )
    elif run.approval_request is not None or mutation is not None:
        raise IncidentReportIntegrityError("remediation artifacts exist without a plan")

    if run.approval_id is None:
        if approval is not None:
            raise IncidentReportIntegrityError("unexpected approval artifact")
    else:
        if approval is None or approval.id != run.approval_id:
            raise IncidentReportIntegrityError("workflow approval artifact is absent or mismatched")
        request = run.approval_request
        if request is None:
            raise IncidentReportIntegrityError("workflow approval scope is absent")
        if (
            approval.ticket_id != ticket.id
            or approval.tool_name != request.tool_name
            or approval.payload_digest != request.payload_digest
            or approval.payload_digest != payload_digest(request.payload)
            or approval.risk_level is not request.risk_level
            or approval.required_level is not request.required_level
            or approval.state_revision != request.state_revision
        ):
            raise IncidentReportIntegrityError("approval does not match the exact workflow scope")

    if mutation is not None:
        approved_payload = run.approval_request.payload if run.approval_request else None
        if (
            approval is None
            or mutation.agent_role is not AgentRole.REMEDIATOR
            or mutation.approval_id != approval.id
            or mutation.tool_name != approval.tool_name
            or mutation.request_payload != approved_payload
            or mutation.risk_level is not approval.risk_level
            or mutation.required_approval is not approval.required_level
        ):
            raise IncidentReportIntegrityError("remediation is not bound to the approved action")
        if (
            mutation.outcome in {ToolCallOutcome.SUCCEEDED, ToolCallOutcome.INDETERMINATE}
            and mutation.approved_by != approval.approved_by
        ):
            raise IncidentReportIntegrityError("remediation approver attribution is inconsistent")

    if (
        run.verification is not None
        and approval is not None
        and approval.state_revision is not None
    ):
        verification_revision = next(
            iter(
                {
                    evidence_by_id[evidence_id].simulator_revision
                    for evidence_id in run.verification.evidence_ids
                }
            )
        )
        if verification_revision <= approval.state_revision:
            raise IncidentReportIntegrityError("verification evidence is not newer than approval")

    if run.status is TicketStatus.RESOLVED:
        if approval is None or approval.status is not ApprovalStatus.CONSUMED:
            raise IncidentReportIntegrityError("resolved workflow lacks consumed approval")
        if mutation is None or mutation.outcome is not ToolCallOutcome.SUCCEEDED:
            raise IncidentReportIntegrityError("resolved workflow lacks successful remediation")
        summary = "Remediation succeeded and fresh verification confirmed recovery."
        disposition = IncidentReportDisposition.RESOLVED
        requires_follow_up = False
        escalation_reason = None
    else:
        if not run.escalation_reason:
            raise IncidentReportIntegrityError("non-resolved workflow lacks escalation reason")
        disposition = IncidentReportDisposition(run.status.value)
        requires_follow_up = True
        escalation_reason = run.escalation_reason
        summary = f"Automated handling stopped safely: {run.escalation_reason}"

    operation = durable_context.operation if durable_context is not None else None
    if operation is not None:
        if mutation is None or approval is None:
            raise IncidentReportIntegrityError("durable claim lacks remediation audit artifacts")
        if (
            operation.approval_id != approval.id
            or operation.tool_name != mutation.tool_name
            or operation.request_payload != mutation.request_payload
            or operation.payload_digest != approval.payload_digest
            or operation.state_revision_before != approval.state_revision
        ):
            raise IncidentReportIntegrityError("durable claim does not match approved tool call")
        if operation.tool_call_id is not None and operation.tool_call_id != mutation.id:
            raise IncidentReportIntegrityError("durable claim references another tool call")
        if operation.outcome == "succeeded" and mutation.outcome is not ToolCallOutcome.SUCCEEDED:
            raise IncidentReportIntegrityError("durable claim outcome conflicts with tool audit")
        if operation.outcome == "indeterminate" and (
            mutation.outcome is not ToolCallOutcome.INDETERMINATE
            or not operation.reconciliation_required
        ):
            raise IncidentReportIntegrityError("durable reconciliation state conflicts with audit")
        if (
            operation.outcome != "indeterminate"
            and mutation.outcome is ToolCallOutcome.INDETERMINATE
        ):
            raise IncidentReportIntegrityError(
                "durable operation understates an indeterminate tool outcome"
            )
        if run.verification is not None and operation.state_revision_after is not None:
            verification_revision = next(
                iter(
                    {
                        evidence_by_id[evidence_id].simulator_revision
                        for evidence_id in run.verification.evidence_ids
                    }
                )
            )
            if verification_revision != operation.state_revision_after:
                raise IncidentReportIntegrityError(
                    "durable claim revision does not match verification evidence"
                )
        claim = IncidentOperationClaim(
            availability=OperationClaimAvailability.DURABLE,
            reason="Irreversible dispatch claim persisted and cross-validated.",
            operation=operation,
        )
    elif mutation is None:
        claim = IncidentOperationClaim(
            availability=OperationClaimAvailability.NOT_APPLICABLE,
            reason="No remediation dispatch was attempted.",
        )
    elif durable_context is not None:
        raise IncidentReportIntegrityError("durable remediation lacks its operation claim")
    else:
        claim = IncidentOperationClaim(
            availability=OperationClaimAvailability.UNAVAILABLE,
            reason="Process-local workflow does not persist an irreversible operation claim.",
        )

    diagnostic_ids = [item.id for item in calls if not item.state_changing]
    return IncidentReport(
        ticket=IncidentTicketDetails.model_validate(ticket.model_dump(exclude={"status"})),
        fault_family=run.fault_family,
        workflow_status=run.status,
        diagnosis=run.diagnosis,
        evidence=run.evidence,
        remediation=remediation,
        approval=approval,
        verification=run.verification,
        operation_claim=claim,
        outcome=IncidentOutcome(
            disposition=disposition,
            summary=summary,
            requires_human_follow_up=requires_follow_up,
            escalation_reason=escalation_reason,
        ),
        audit_references=IncidentAuditReferences(
            workflow_revision=run.revision,
            transition_revisions=transition_revisions,
            evidence_ids=[item.id for item in run.evidence],
            diagnostic_tool_call_ids=diagnostic_ids,
            remediation_tool_call_id=mutation.id if mutation is not None else None,
            remediation_operation_id=operation.id if operation is not None else None,
        ),
        completed_at=terminal_transition.timestamp,
        generated_at=generated_at,
    )
