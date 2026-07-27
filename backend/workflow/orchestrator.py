"""Evidence-backed deterministic workflow for the first stale-DNS scenario."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from ipaddress import ip_address
from uuid import UUID

from pydantic import BaseModel, Field

from backend.models import (
    AgentRole,
    ApprovalStatus,
    Diagnosis,
    EvidenceRecord,
    GetAssetResult,
    IncidentCategory,
    InvestigationResult,
    RemediationPlan,
    ResolveHostnameResult,
    RiskLevel,
    SearchRunbooksResult,
    Severity,
    Ticket,
    TicketStatus,
    TriageResult,
    UpdateDnsRecordResult,
    VerificationResult,
    WorkflowRunLimits,
)
from backend.models.base import ContractModel, JsonObject
from backend.tools import ToolExecutionContext, ToolGateway
from backend.tools.exceptions import ToolGatewayError, ToolTimeoutError

from .errors import (
    UnsupportedWorkflowError,
    WorkflowNotReadyError,
    WorkflowRunNotFoundError,
)
from .state_machine import (
    IncidentWorkflow,
    TransitionPrecondition,
    WorkflowActor,
    WorkflowActorKind,
    WorkflowTransitionEvent,
)

SQL_ASSET_ID = UUID("10000000-0000-4000-8000-000000000005")
SQL_HOSTNAME = "sql.internal"

TransitionObserver = Callable[[WorkflowTransitionEvent], None]


class WorkflowRun(ContractModel):
    """Serializable current view of one deterministic incident run."""

    ticket_id: UUID
    status: TicketStatus = TicketStatus.NEW
    revision: int = Field(default=0, ge=0)
    triage: TriageResult | None = None
    investigation: InvestigationResult | None = None
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    diagnosis: Diagnosis | None = None
    remediation_plan: RemediationPlan | None = None
    approval_id: UUID | None = None
    remediation_tool_call_id: UUID | None = None
    verification: VerificationResult | None = None
    diagnostic_tool_calls_used: int = Field(default=0, ge=0)
    escalation_reason: str | None = None


@dataclass(slots=True)
class _RunContext:
    workflow: IncidentWorkflow
    view: WorkflowRun
    remediation_payload: JsonObject | None = None
    approval_state_revision: int | None = None


class StaleDnsWorkflow:
    """One complete deterministic workflow with a hard human pause."""

    def __init__(
        self,
        gateway: ToolGateway,
        *,
        clock: Callable[[], datetime],
        limits: WorkflowRunLimits | None = None,
        transition_observer: TransitionObserver | None = None,
    ) -> None:
        self.gateway = gateway
        self.clock = clock
        self.limits = limits or WorkflowRunLimits()
        self.transition_observer = transition_observer
        self._runs: dict[UUID, _RunContext] = {}

    async def prepare(self, ticket: Ticket) -> WorkflowRun:
        """Triage, investigate, diagnose, plan, and request exact approval."""

        if ticket.status is not TicketStatus.NEW:
            raise UnsupportedWorkflowError("a workflow must start from a NEW ticket")
        if ticket.category is not IncidentCategory.DNS_FAILURE:
            raise UnsupportedWorkflowError("the first deterministic workflow supports DNS tickets")
        if ticket.id in self._runs:
            raise WorkflowNotReadyError(f"workflow already exists for ticket {ticket.id}")

        context = _RunContext(
            workflow=IncidentWorkflow(ticket_id=ticket.id, clock=self.clock),
            view=WorkflowRun(ticket_id=ticket.id),
        )
        self._runs[ticket.id] = context

        context.view.triage = TriageResult(
            ticket_id=ticket.id,
            category=IncidentCategory.DNS_FAILURE,
            severity=ticket.severity or Severity.HIGH,
            affected_asset_id=ticket.affected_asset_id,
        )
        self._transition(
            context,
            TicketStatus.TRIAGED,
            WorkflowActor("triage-agent", WorkflowActorKind.TRIAGE),
            "Ticket classified as an internal DNS incident",
            TransitionPrecondition.TRIAGE_COMPLETE,
        )
        self._transition(
            context,
            TicketStatus.INVESTIGATING,
            WorkflowActor("investigator-agent", WorkflowActorKind.INVESTIGATOR),
            "Begin bounded read-only investigation",
            TransitionPrecondition.TRIAGE_COMPLETE,
        )

        asset_observation = await self._diagnostic(
            context,
            "get_asset",
            {"asset_id": str(SQL_ASSET_ID)},
            AgentRole.INVESTIGATOR,
            "Read authoritative SQL server inventory",
        )
        if asset_observation is None:
            return context.view.model_copy(deep=True)
        asset_result = GetAssetResult.model_validate(asset_observation.data)

        dns_observation = await self._diagnostic(
            context,
            "resolve_hostname",
            {"hostname": SQL_HOSTNAME},
            AgentRole.INVESTIGATOR,
            "Resolve the application database hostname",
        )
        if dns_observation is None:
            return context.view.model_copy(deep=True)
        dns_result = ResolveHostnameResult.model_validate(dns_observation.data)

        runbook_observation = await self._diagnostic(
            context,
            "search_runbooks",
            {"query": "stale DNS record hostname inventory mismatch", "limit": 3},
            AgentRole.INVESTIGATOR,
            "Retrieve cited troubleshooting guidance as untrusted evidence",
        )
        if runbook_observation is None:
            return context.view.model_copy(deep=True)
        runbook_result = SearchRunbooksResult.model_validate(runbook_observation.data)

        if (
            not asset_result.found
            or asset_result.asset is None
            or not dns_result.resolved
            or dns_result.ip_address is None
        ):
            self._escalate(context, "Required DNS or asset evidence is unavailable")
            return context.view.model_copy(deep=True)
        if not any(match.runbook_id == "RB-DNS-001" for match in runbook_result.matches):
            self._escalate(context, "Relevant stale-DNS runbook evidence is unavailable")
            return context.view.model_copy(deep=True)

        expected_ip = asset_result.asset.ip_address
        if dns_result.ip_address == expected_ip:
            self._escalate(context, "Stale DNS was not confirmed by current evidence")
            return context.view.model_copy(deep=True)

        evidence_ids = [item.id for item in context.view.evidence]
        context.view.investigation = InvestigationResult(
            ticket_id=ticket.id,
            hypothesis="sql.internal resolves to an address that differs from inventory",
            evidence_ids=evidence_ids,
            tool_calls_used=context.view.diagnostic_tool_calls_used,
        )
        context.view.diagnosis = Diagnosis(
            ticket_id=ticket.id,
            root_cause="stale DNS record for sql.internal",
            confidence=1.0,
            evidence_ids=evidence_ids,
            alternatives_considered=["SQL service outage", "network port failure"],
            needs_escalation=False,
        )
        self._transition(
            context,
            TicketStatus.DIAGNOSED,
            WorkflowActor("investigator-agent", WorkflowActorKind.INVESTIGATOR),
            "Inventory and resolver evidence confirm a stale DNS record",
            TransitionPrecondition.DIAGNOSIS_COMPLETE,
        )

        context.view.remediation_plan = RemediationPlan(
            action=f"Update {SQL_HOSTNAME} to {expected_ip}",
            target_asset_id=SQL_ASSET_ID,
            tool_name="update_dns_record",
            risk_level=RiskLevel.HIGH,
            expected_result="The hostname resolves to the authoritative SQL server address",
            rollback_plan=f"Restore the previous DNS address {dns_result.ip_address}",
            evidence_ids=evidence_ids,
        )
        context.remediation_payload = {
            "hostname": SQL_HOSTNAME,
            "new_ip": str(expected_ip),
        }
        approval = self.gateway.request_approval(
            "update_dns_record",
            context.remediation_payload,
            ticket_id=ticket.id,
            requested_by="remediation-planner-agent",
            reason="Evidence confirms the exact stale DNS record and replacement address",
        )
        context.view.approval_id = approval.id
        context.approval_state_revision = approval.state_revision
        self._transition(
            context,
            TicketStatus.AWAITING_APPROVAL,
            WorkflowActor(
                "remediation-planner-agent",
                WorkflowActorKind.REMEDIATION_PLANNER,
            ),
            "Exact DNS update is ready for independent human approval",
            TransitionPrecondition.REMEDIATION_PLAN_COMPLETE,
        )
        return context.view.model_copy(deep=True)

    async def complete(self, ticket_id: UUID) -> WorkflowRun:
        """Execute an approved action and independently verify fresh state."""

        context = self._get_context(ticket_id)
        if context.view.status is not TicketStatus.AWAITING_APPROVAL:
            raise WorkflowNotReadyError("workflow is not awaiting approval")
        if context.view.approval_id is None or context.remediation_payload is None:
            raise WorkflowNotReadyError("workflow has no complete remediation proposal")

        approval = self.gateway.approvals.get(context.view.approval_id)
        if approval.status in {
            ApprovalStatus.REJECTED,
            ApprovalStatus.EXPIRED,
            ApprovalStatus.CONSUMED,
        }:
            self._escalate(
                context,
                f"Human approval is {approval.status.value}; remediation will not run",
            )
            return context.view.model_copy(deep=True)
        if approval.status is not ApprovalStatus.APPROVED or approval.approved_by is None:
            raise WorkflowNotReadyError("approval has not been granted")

        self._transition(
            context,
            TicketStatus.APPROVED,
            WorkflowActor(approval.approved_by, WorkflowActorKind.HUMAN_REVIEWER),
            "Authenticated human approved the exact action",
            TransitionPrecondition.APPROVAL_GRANTED,
        )
        self._transition(
            context,
            TicketStatus.REMEDIATING,
            WorkflowActor("workflow-application", WorkflowActorKind.APPLICATION),
            "Revalidate and execute the approved action",
            TransitionPrecondition.APPROVAL_CURRENT,
        )

        try:
            raw_result, tool_call = await self.gateway.execute_with_record(
                "update_dns_record",
                context.remediation_payload,
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.REMEDIATOR,
                    actor_id="remediator-agent",
                    approval_id=context.view.approval_id,
                ),
            )
            result = UpdateDnsRecordResult.model_validate(raw_result)
        except ToolGatewayError as exc:
            self._escalate(context, f"Approved remediation failed safely: {exc}")
            return context.view.model_copy(deep=True)

        context.view.remediation_tool_call_id = tool_call.id
        if not result.success:
            self._escalate(context, "Approved remediation returned an unsuccessful result")
            return context.view.model_copy(deep=True)

        self._transition(
            context,
            TicketStatus.VERIFYING,
            WorkflowActor("workflow-application", WorkflowActorKind.APPLICATION),
            "Remediation outcome recorded; begin independent verification",
            TransitionPrecondition.REMEDIATION_RECORDED,
        )
        verification_evidence = await self._diagnostic(
            context,
            "resolve_hostname",
            {"hostname": SQL_HOSTNAME},
            AgentRole.VERIFIER,
            "Freshly resolve the remediated hostname",
        )
        if verification_evidence is None:
            return context.view.model_copy(deep=True)

        verification_result = ResolveHostnameResult.model_validate(verification_evidence.data)
        expected_ip = ip_address(str(context.remediation_payload["new_ip"]))
        approved_revision = (
            context.approval_state_revision if context.approval_state_revision is not None else -1
        )
        is_fresh = verification_evidence.simulator_revision > approved_revision
        success = (
            is_fresh
            and verification_result.resolved
            and verification_result.ip_address == expected_ip
        )
        context.view.verification = VerificationResult(
            success=success,
            checks_performed=["resolve_hostname"],
            evidence_ids=[verification_evidence.id],
            unresolved_conditions=(
                [] if success else ["DNS does not match the approved address with fresh evidence"]
            ),
            recommendation="resolve ticket" if success else "escalate for manual investigation",
        )
        if success:
            self._transition(
                context,
                TicketStatus.RESOLVED,
                WorkflowActor("verifier-agent", WorkflowActorKind.VERIFIER),
                "Fresh DNS evidence confirms the approved address",
                TransitionPrecondition.FRESH_VERIFICATION_SUCCEEDED,
            )
        else:
            self._escalate(context, "Independent verification did not confirm resolution")
        return context.view.model_copy(deep=True)

    def get(self, ticket_id: UUID) -> WorkflowRun:
        return self._get_context(ticket_id).view.model_copy(deep=True)

    async def _diagnostic(
        self,
        context: _RunContext,
        tool_name: str,
        payload: JsonObject,
        role: AgentRole,
        summary: str,
    ) -> EvidenceRecord | None:
        for attempt in range(1, self.limits.max_diagnostic_attempts_per_tool + 1):
            if context.view.diagnostic_tool_calls_used >= self.limits.max_diagnostic_tool_calls:
                self._escalate(context, "Diagnostic tool-call limit exhausted")
                return None

            context.view.diagnostic_tool_calls_used += 1
            try:
                result, tool_call = await self.gateway.execute_with_record(
                    tool_name,
                    payload,
                    ToolExecutionContext(
                        ticket_id=context.view.ticket_id,
                        agent_role=role,
                        actor_id=f"{role.value}-agent",
                    ),
                )
            except ToolTimeoutError:
                if attempt < self.limits.max_diagnostic_attempts_per_tool:
                    continue
                self._escalate(
                    context,
                    f"Diagnostic tool timed out after {attempt} bounded attempts",
                )
                return None
            except ToolGatewayError as exc:
                self._escalate(context, f"Diagnostic tool failed safely: {exc}")
                return None
            break

        evidence = EvidenceRecord(
            ticket_id=context.view.ticket_id,
            tool_call_id=tool_call.id,
            source_tool=tool_name,
            collected_by=role,
            simulator_revision=self._backend_revision(),
            summary=summary,
            data=_result_payload(result),
        )
        context.view.evidence.append(evidence)
        return evidence

    def _transition(
        self,
        context: _RunContext,
        new_status: TicketStatus,
        actor: WorkflowActor,
        reason: str,
        *preconditions: TransitionPrecondition,
    ) -> None:
        event = context.workflow.transition(
            new_status=new_status,
            actor=actor,
            reason=reason,
            expected_revision=context.workflow.revision,
            preconditions=frozenset(preconditions),
        )
        context.view.status = event.new_status
        context.view.revision = event.revision
        if self.transition_observer is not None:
            self.transition_observer(event)

    def _escalate(self, context: _RunContext, reason: str) -> None:
        if context.view.status is TicketStatus.ESCALATED:
            return
        self._transition(
            context,
            TicketStatus.ESCALATED,
            WorkflowActor("workflow-application", WorkflowActorKind.APPLICATION),
            reason,
            TransitionPrecondition.ESCALATION_REQUIRED,
        )
        context.view.escalation_reason = reason

    def _get_context(self, ticket_id: UUID) -> _RunContext:
        try:
            return self._runs[ticket_id]
        except KeyError as exc:
            raise WorkflowRunNotFoundError(f"no workflow exists for ticket {ticket_id}") from exc

    def _backend_revision(self) -> int:
        revision = getattr(self.gateway.backend, "state_revision", None)
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise UnsupportedWorkflowError("deterministic workflow requires a revisioned backend")
        return revision


def _result_payload(result: BaseModel) -> JsonObject:
    return result.model_dump(mode="json")
