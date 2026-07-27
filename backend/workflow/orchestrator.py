"""Evidence-backed deterministic workflows for the five supported fault families."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from ipaddress import ip_address
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from backend.models import (
    AgentRole,
    ApprovalLevel,
    ApprovalStatus,
    CheckDiskUsageResult,
    CheckPortResult,
    CheckServiceStatusResult,
    DeleteTempFilesResult,
    Diagnosis,
    EvidenceRecord,
    FaultFamily,
    GetAssetResult,
    GetRecentEventsResult,
    IncidentCategory,
    InvestigationResult,
    QuerySystemMetricsResult,
    RemediationPlan,
    ResolveHostnameResult,
    RestartProcessResult,
    RestartServiceResult,
    RiskLevel,
    SearchRunbooksResult,
    ServiceState,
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

ACCOUNTING_PC_03_ID = UUID("10000000-0000-4000-8000-000000000003")
FILE_SERVER_ID = UUID("10000000-0000-4000-8000-000000000004")
SQL_ASSET_ID = UUID("10000000-0000-4000-8000-000000000005")
DNS_ASSET_ID = UUID("10000000-0000-4000-8000-000000000006")
INTRANET_WEB_ID = UUID("10000000-0000-4000-8000-000000000007")
SQL_HOSTNAME = "sql.internal"
TEN_GIB = 10 * 1024**3

TransitionObserver = Callable[[WorkflowTransitionEvent], None]


class WorkflowApprovalRequest(ContractModel):
    """Read-only public view of the exact server-generated approval scope."""

    tool_name: str = Field(min_length=1)
    payload: JsonObject
    payload_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    state_revision: int = Field(ge=0)
    risk_level: RiskLevel
    required_level: ApprovalLevel


class WorkflowRun(ContractModel):
    """Serializable current view of one deterministic incident run."""

    ticket_id: UUID
    fault_family: FaultFamily
    status: TicketStatus = TicketStatus.NEW
    revision: int = Field(default=0, ge=0)
    triage: TriageResult | None = None
    investigation: InvestigationResult | None = None
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    diagnosis: Diagnosis | None = None
    remediation_plan: RemediationPlan | None = None
    approval_id: UUID | None = None
    approval_request: WorkflowApprovalRequest | None = None
    remediation_tool_call_id: UUID | None = None
    verification: VerificationResult | None = None
    diagnostic_tool_calls_used: int = Field(default=0, ge=0)
    escalation_reason: str | None = None


@dataclass(frozen=True, slots=True)
class _ActionProposal:
    investigation: InvestigationResult
    diagnosis: Diagnosis
    remediation_plan: RemediationPlan
    tool_name: str
    payload: JsonObject
    state: JsonObject = field(default_factory=dict)


@dataclass(slots=True)
class _RunContext:
    workflow: IncidentWorkflow
    view: WorkflowRun
    strategy: _WorkflowStrategy
    remediation_tool_name: str | None = None
    remediation_payload: JsonObject | None = None
    approval_state_revision: int | None = None
    remediation_state_revision: int | None = None
    strategy_state: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WorkflowDurableContext:
    """Persistence-neutral state that is intentionally absent from the public view."""

    remediation_tool_name: str | None
    remediation_payload: JsonObject | None
    approval_state_revision: int | None
    remediation_state_revision: int | None
    strategy_state: JsonObject


class _WorkflowStrategy(Protocol):
    family: FaultFamily
    category: IncidentCategory
    incident_asset_id: UUID
    triage_reason: str

    async def prepare(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
        ticket: Ticket,
    ) -> _ActionProposal | None: ...

    def write_succeeded(self, result: BaseModel) -> bool: ...

    async def verify(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
    ) -> VerificationResult | None: ...


class DeterministicWorkflowService:
    """One shared run store and safety envelope for all five workflows."""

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
        strategies: tuple[_WorkflowStrategy, ...] = (
            _StaleDnsStrategy(),
            _StoppedSqlStrategy(),
            _DiskExhaustionStrategy(),
            _HighCpuStrategy(),
            _UnreachableDnsStrategy(),
        )
        self._strategies = {strategy.family: strategy for strategy in strategies}

    async def prepare(self, ticket: Ticket, fault_family: FaultFamily) -> WorkflowRun:
        """Run bounded diagnostics and freeze one exact approval proposal."""

        family = FaultFamily(fault_family)
        strategy = self._strategies[family]
        if ticket.status is not TicketStatus.NEW:
            raise UnsupportedWorkflowError("a workflow must start from a NEW ticket")
        if ticket.id in self._runs:
            raise WorkflowNotReadyError(f"workflow already exists for ticket {ticket.id}")
        if (
            ticket.category is not strategy.category
            or ticket.affected_asset_id != strategy.incident_asset_id
        ):
            raise UnsupportedWorkflowError(
                f"{family.value} requires category {strategy.category.value} and affected "
                f"asset {strategy.incident_asset_id}"
            )

        context = _RunContext(
            workflow=IncidentWorkflow(ticket_id=ticket.id, clock=self.clock),
            view=WorkflowRun(ticket_id=ticket.id, fault_family=family),
            strategy=strategy,
        )
        self._runs[ticket.id] = context
        context.view.triage = TriageResult(
            ticket_id=ticket.id,
            category=strategy.category,
            severity=ticket.severity or Severity.HIGH,
            affected_asset_id=ticket.affected_asset_id,
        )
        self._transition(
            context,
            TicketStatus.TRIAGED,
            WorkflowActor("triage-agent", WorkflowActorKind.TRIAGE),
            strategy.triage_reason,
            TransitionPrecondition.TRIAGE_COMPLETE,
        )
        self._transition(
            context,
            TicketStatus.INVESTIGATING,
            WorkflowActor("investigator-agent", WorkflowActorKind.INVESTIGATOR),
            "Begin bounded read-only investigation",
            TransitionPrecondition.TRIAGE_COMPLETE,
        )

        proposal = await strategy.prepare(self, context, ticket)
        if proposal is None:
            return context.view.model_copy(deep=True)

        context.view.investigation = proposal.investigation
        context.view.diagnosis = proposal.diagnosis
        context.view.remediation_plan = proposal.remediation_plan
        context.remediation_tool_name = proposal.tool_name
        context.remediation_payload = dict(proposal.payload)
        context.strategy_state = dict(proposal.state)
        self._transition(
            context,
            TicketStatus.DIAGNOSED,
            WorkflowActor("investigator-agent", WorkflowActorKind.INVESTIGATOR),
            f"Current evidence confirms {family.value}",
            TransitionPrecondition.DIAGNOSIS_COMPLETE,
        )

        approval = self.gateway.request_approval(
            proposal.tool_name,
            proposal.payload,
            ticket_id=ticket.id,
            requested_by="remediation-planner-agent",
            reason=f"Evidence supports the exact {family.value} remediation payload",
        )
        context.view.approval_id = approval.id
        if approval.state_revision is None:
            raise UnsupportedWorkflowError(
                "deterministic workflow approval requires a revisioned backend"
            )
        context.view.approval_request = WorkflowApprovalRequest(
            tool_name=approval.tool_name,
            payload=dict(proposal.payload),
            payload_digest=approval.payload_digest,
            state_revision=approval.state_revision,
            risk_level=approval.risk_level,
            required_level=approval.required_level,
        )
        context.approval_state_revision = approval.state_revision
        self._transition(
            context,
            TicketStatus.AWAITING_APPROVAL,
            WorkflowActor(
                "remediation-planner-agent",
                WorkflowActorKind.REMEDIATION_PLANNER,
            ),
            "Exact remediation is ready for independent human approval",
            TransitionPrecondition.REMEDIATION_PLAN_COMPLETE,
        )
        return context.view.model_copy(deep=True)

    async def complete(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> WorkflowRun:
        """Execute one approved write and verify one coherent post-write snapshot."""

        context = self._get_context(ticket_id, fault_family)
        if context.view.status is not TicketStatus.AWAITING_APPROVAL:
            raise WorkflowNotReadyError("workflow is not awaiting approval")
        if (
            context.view.approval_id is None
            or context.remediation_payload is None
            or context.remediation_tool_name is None
        ):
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
            "Revalidate and execute the approved action once",
            TransitionPrecondition.APPROVAL_CURRENT,
        )

        try:
            result, tool_call = await self.gateway.execute_with_record(
                context.remediation_tool_name,
                context.remediation_payload,
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.REMEDIATOR,
                    actor_id="remediator-agent",
                    approval_id=context.view.approval_id,
                ),
            )
        except ToolGatewayError as exc:
            self._escalate(context, f"Approved remediation failed safely: {exc}")
            return context.view.model_copy(deep=True)

        context.view.remediation_tool_call_id = tool_call.id
        context.remediation_state_revision = self._backend_revision()
        approved_revision = context.approval_state_revision
        if (
            not context.strategy.write_succeeded(result)
            or approved_revision is None
            or context.remediation_state_revision <= approved_revision
        ):
            self._escalate(
                context,
                "Approved remediation did not return a successful state-changing result",
            )
            return context.view.model_copy(deep=True)

        self._transition(
            context,
            TicketStatus.VERIFYING,
            WorkflowActor("workflow-application", WorkflowActorKind.APPLICATION),
            "Remediation outcome recorded; begin independent verification",
            TransitionPrecondition.REMEDIATION_RECORDED,
        )
        verification = await context.strategy.verify(self, context)
        if verification is None:
            return context.view.model_copy(deep=True)
        context.view.verification = verification
        if verification.success:
            self._transition(
                context,
                TicketStatus.RESOLVED,
                WorkflowActor("verifier-agent", WorkflowActorKind.VERIFIER),
                "Fresh evidence from one post-write revision confirms recovery",
                TransitionPrecondition.FRESH_VERIFICATION_SUCCEEDED,
            )
        else:
            self._escalate(context, "Independent verification did not confirm resolution")
        return context.view.model_copy(deep=True)

    def get(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> WorkflowRun:
        return self._get_context(ticket_id, fault_family).view.model_copy(deep=True)

    def durable_context(self, ticket_id: UUID) -> WorkflowDurableContext:
        """Return a defensive copy of the hidden context needed for restart recovery."""

        context = self._get_context(ticket_id)
        return WorkflowDurableContext(
            remediation_tool_name=context.remediation_tool_name,
            remediation_payload=(
                dict(context.remediation_payload)
                if context.remediation_payload is not None
                else None
            ),
            approval_state_revision=context.approval_state_revision,
            remediation_state_revision=context.remediation_state_revision,
            strategy_state=dict(context.strategy_state),
        )

    def restore(
        self,
        view: WorkflowRun,
        durable: WorkflowDurableContext,
    ) -> None:
        """Rehydrate one validated aggregate into this short-lived coordinator."""

        if view.ticket_id in self._runs:
            raise WorkflowNotReadyError(f"workflow already exists for ticket {view.ticket_id}")
        strategy = self._strategies[view.fault_family]
        self._runs[view.ticket_id] = _RunContext(
            workflow=IncidentWorkflow(
                ticket_id=view.ticket_id,
                clock=self.clock,
                status=view.status,
                revision=view.revision,
            ),
            view=view.model_copy(deep=True),
            strategy=strategy,
            remediation_tool_name=durable.remediation_tool_name,
            remediation_payload=(
                dict(durable.remediation_payload)
                if durable.remediation_payload is not None
                else None
            ),
            approval_state_revision=durable.approval_state_revision,
            remediation_state_revision=durable.remediation_state_revision,
            strategy_state=dict(durable.strategy_state),
        )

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

    def _coherent_verification(
        self,
        context: _RunContext,
        evidence: list[EvidenceRecord],
    ) -> bool:
        revision = context.remediation_state_revision
        return (
            revision is not None
            and bool(evidence)
            and all(item.collected_by is AgentRole.VERIFIER for item in evidence)
            and all(item.simulator_revision == revision for item in evidence)
            and self._backend_revision() == revision
        )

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

    def _get_context(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> _RunContext:
        try:
            context = self._runs[ticket_id]
        except KeyError as exc:
            raise WorkflowRunNotFoundError(f"no workflow exists for ticket {ticket_id}") from exc
        if fault_family is not None and context.view.fault_family is not FaultFamily(fault_family):
            raise WorkflowRunNotFoundError(
                f"workflow for ticket {ticket_id} is not {FaultFamily(fault_family).value}"
            )
        return context

    def _backend_revision(self) -> int:
        revision = getattr(self.gateway.backend, "state_revision", None)
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise UnsupportedWorkflowError("deterministic workflow requires a revisioned backend")
        return revision


class _StaleDnsStrategy:
    family = FaultFamily.STALE_DNS_RECORD
    category = IncidentCategory.DNS_FAILURE
    incident_asset_id = ACCOUNTING_PC_03_ID
    triage_reason = "Ticket classified as an internal stale-DNS incident"

    async def prepare(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
        ticket: Ticket,
    ) -> _ActionProposal | None:
        asset_evidence = await service._diagnostic(
            context,
            "get_asset",
            {"asset_id": str(SQL_ASSET_ID)},
            AgentRole.INVESTIGATOR,
            "Read authoritative SQL server inventory",
        )
        dns_evidence = (
            await service._diagnostic(
                context,
                "resolve_hostname",
                {"hostname": SQL_HOSTNAME},
                AgentRole.INVESTIGATOR,
                "Resolve the application database hostname",
            )
            if asset_evidence is not None
            else None
        )
        runbook_evidence = (
            await service._diagnostic(
                context,
                "search_runbooks",
                {"query": "stale DNS record hostname inventory mismatch", "limit": 3},
                AgentRole.INVESTIGATOR,
                "Retrieve cited stale-DNS guidance as untrusted evidence",
            )
            if dns_evidence is not None
            else None
        )
        if asset_evidence is None or dns_evidence is None or runbook_evidence is None:
            return None
        asset = GetAssetResult.model_validate(asset_evidence.data)
        dns = ResolveHostnameResult.model_validate(dns_evidence.data)
        runbooks = SearchRunbooksResult.model_validate(runbook_evidence.data)
        if (
            not asset.found
            or asset.asset is None
            or not dns.resolved
            or dns.ip_address is None
            or dns.error is not None
        ):
            service._escalate(context, "Required DNS or asset evidence is unavailable")
            return None
        if not _has_runbook(runbooks, "RB-DNS-001"):
            service._escalate(context, "Relevant stale-DNS runbook evidence is unavailable")
            return None
        expected_ip = asset.asset.ip_address
        if dns.ip_address == expected_ip:
            service._escalate(context, "Stale DNS was not confirmed by current evidence")
            return None
        evidence_ids = _evidence_ids(context)
        return _ActionProposal(
            investigation=InvestigationResult(
                ticket_id=ticket.id,
                hypothesis="sql.internal resolves to an address that differs from inventory",
                evidence_ids=evidence_ids,
                tool_calls_used=context.view.diagnostic_tool_calls_used,
            ),
            diagnosis=Diagnosis(
                ticket_id=ticket.id,
                root_cause="stale DNS record for sql.internal",
                confidence=1.0,
                evidence_ids=evidence_ids,
                alternatives_considered=["SQL service outage", "network port failure"],
                needs_escalation=False,
            ),
            remediation_plan=RemediationPlan(
                action=f"Update {SQL_HOSTNAME} to {expected_ip}",
                target_asset_id=SQL_ASSET_ID,
                tool_name="update_dns_record",
                risk_level=RiskLevel.HIGH,
                expected_result="The hostname resolves to the authoritative SQL server address",
                rollback_plan=f"Restore the previous DNS address {dns.ip_address}",
                evidence_ids=evidence_ids,
            ),
            tool_name="update_dns_record",
            payload={"hostname": SQL_HOSTNAME, "new_ip": str(expected_ip)},
        )

    def write_succeeded(self, result: BaseModel) -> bool:
        parsed = UpdateDnsRecordResult.model_validate(result)
        return parsed.success and parsed.error is None and parsed.new_ip == ip_address("10.20.0.10")

    async def verify(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
    ) -> VerificationResult | None:
        evidence = await service._diagnostic(
            context,
            "resolve_hostname",
            {"hostname": SQL_HOSTNAME},
            AgentRole.VERIFIER,
            "Freshly resolve the remediated hostname",
        )
        if evidence is None:
            return None
        result = ResolveHostnameResult.model_validate(evidence.data)
        if context.remediation_payload is None:
            raise WorkflowNotReadyError("workflow has no remediation payload")
        expected = ip_address(str(context.remediation_payload["new_ip"]))
        success = (
            service._coherent_verification(context, [evidence])
            and result.error is None
            and result.resolved
            and result.ip_address == expected
        )
        return _verification(
            success,
            ["resolve_hostname"],
            [evidence],
            "DNS does not match the approved address with fresh coherent evidence",
        )


class _StoppedSqlStrategy:
    family = FaultFamily.SQL_SERVICE_STOPPED
    category = IncidentCategory.DATABASE_CONNECTION_FAILURE
    incident_asset_id = SQL_ASSET_ID
    triage_reason = "Ticket classified as a stopped SQL service incident"

    async def prepare(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
        ticket: Ticket,
    ) -> _ActionProposal | None:
        observations = await _collect(
            service,
            context,
            (
                ("get_asset", {"asset_id": str(SQL_ASSET_ID)}, "Read SQL server inventory"),
                (
                    "resolve_hostname",
                    {"hostname": SQL_HOSTNAME},
                    "Confirm SQL hostname reaches the inventory address",
                ),
                (
                    "check_service_status",
                    {"asset_id": str(SQL_ASSET_ID), "service_name": "mssqlserver"},
                    "Read MSSQLSERVER state",
                ),
                (
                    "check_port",
                    {"asset_id": str(SQL_ASSET_ID), "port": 1433},
                    "Check SQL port 1433",
                ),
                (
                    "get_recent_events",
                    {"asset_id": str(SQL_ASSET_ID), "limit": 20},
                    "Read recent SQL server events",
                ),
                (
                    "search_runbooks",
                    {"query": "SQL database service stopped port connection", "limit": 3},
                    "Retrieve cited stopped-SQL guidance as untrusted evidence",
                ),
            ),
        )
        if observations is None:
            return None
        asset = GetAssetResult.model_validate(observations[0].data)
        dns = ResolveHostnameResult.model_validate(observations[1].data)
        status = CheckServiceStatusResult.model_validate(observations[2].data)
        port = CheckPortResult.model_validate(observations[3].data)
        events = GetRecentEventsResult.model_validate(observations[4].data)
        runbooks = SearchRunbooksResult.model_validate(observations[5].data)
        supported = (
            asset.found
            and asset.asset is not None
            and asset.asset.ip_address == ip_address("10.20.0.10")
            and dns.error is None
            and dns.resolved
            and dns.ip_address == asset.asset.ip_address
            and status.error is None
            and status.exists
            and status.state is ServiceState.STOPPED
            and port.error is None
            and not port.reachable
            and _has_event_metadata(
                events,
                "service_stopped",
                {"service_name": "mssqlserver"},
            )
            and _has_runbook(runbooks, "RB-SQL-001")
        )
        if not supported:
            service._escalate(context, "Stopped SQL service was not confirmed by coherent evidence")
            return None
        evidence_ids = _evidence_ids(context)
        return _ActionProposal(
            InvestigationResult(
                ticket_id=ticket.id,
                hypothesis=(
                    "MSSQLSERVER is stopped while DNS remains correct and port 1433 is closed"
                ),
                evidence_ids=evidence_ids,
                tool_calls_used=context.view.diagnostic_tool_calls_used,
            ),
            Diagnosis(
                ticket_id=ticket.id,
                root_cause="MSSQLSERVER stopped on SQL-SERVER-01",
                confidence=1.0,
                evidence_ids=evidence_ids,
                alternatives_considered=["stale DNS record", "network-only port failure"],
                needs_escalation=False,
            ),
            RemediationPlan(
                action="Restart MSSQLSERVER once",
                target_asset_id=SQL_ASSET_ID,
                tool_name="restart_service",
                risk_level=RiskLevel.MEDIUM,
                expected_result="MSSQLSERVER is running and port 1433 is reachable",
                rollback_plan="No automatic rollback; escalate if fresh checks fail",
                evidence_ids=evidence_ids,
            ),
            "restart_service",
            {"asset_id": str(SQL_ASSET_ID), "service_name": "mssqlserver"},
        )

    def write_succeeded(self, result: BaseModel) -> bool:
        parsed = RestartServiceResult.model_validate(result)
        return (
            parsed.success
            and parsed.error is None
            and parsed.previous_state is ServiceState.STOPPED
            and parsed.new_state is ServiceState.RUNNING
        )

    async def verify(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
    ) -> VerificationResult | None:
        evidence = await _collect_verification(
            service,
            context,
            (
                (
                    "check_service_status",
                    {"asset_id": str(SQL_ASSET_ID), "service_name": "mssqlserver"},
                    "Freshly check MSSQLSERVER state",
                ),
                (
                    "check_port",
                    {"asset_id": str(SQL_ASSET_ID), "port": 1433},
                    "Freshly check SQL port 1433",
                ),
            ),
        )
        if evidence is None:
            return None
        status = CheckServiceStatusResult.model_validate(evidence[0].data)
        port = CheckPortResult.model_validate(evidence[1].data)
        success = (
            service._coherent_verification(context, evidence)
            and status.error is None
            and status.exists
            and status.state is ServiceState.RUNNING
            and port.error is None
            and port.reachable
        )
        return _verification(
            success,
            ["check_service_status", "check_port"],
            evidence,
            "SQL service and port did not recover in one coherent snapshot",
        )


class _DiskExhaustionStrategy:
    family = FaultFamily.DISK_FULL
    category = IncidentCategory.DISK_SPACE_EXHAUSTION
    incident_asset_id = FILE_SERVER_ID
    triage_reason = "Ticket classified as a disk-exhaustion incident"

    async def prepare(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
        ticket: Ticket,
    ) -> _ActionProposal | None:
        observations = await _collect(
            service,
            context,
            (
                ("get_asset", {"asset_id": str(FILE_SERVER_ID)}, "Read file server inventory"),
                (
                    "check_disk_usage",
                    {"asset_id": str(FILE_SERVER_ID), "mount": "/"},
                    "Measure current root-mount utilization",
                ),
                (
                    "get_recent_events",
                    {"asset_id": str(FILE_SERVER_ID), "limit": 20},
                    "Read recent file server events",
                ),
                (
                    "search_runbooks",
                    {"query": "disk full write failure temporary files", "limit": 3},
                    "Retrieve cited disk-exhaustion guidance as untrusted evidence",
                ),
            ),
        )
        if observations is None:
            return None
        asset = GetAssetResult.model_validate(observations[0].data)
        usage = CheckDiskUsageResult.model_validate(observations[1].data)
        events = GetRecentEventsResult.model_validate(observations[2].data)
        runbooks = SearchRunbooksResult.model_validate(observations[3].data)
        supported = (
            asset.found
            and asset.asset is not None
            and usage.error is None
            and usage.mount == "/"
            and usage.utilization_percent >= 95.0
            and _has_threshold_event(
                events,
                "disk_exhaustion",
                fixed_metadata={"mount": "/"},
                numeric_key="utilization_percent",
                minimum=95.0,
            )
            and _has_runbook(runbooks, "RB-DISK-001")
        )
        if not supported:
            service._escalate(context, "Disk exhaustion was not confirmed by coherent evidence")
            return None
        evidence_ids = _evidence_ids(context)
        return _ActionProposal(
            InvestigationResult(
                ticket_id=ticket.id,
                hypothesis="FILE-SERVER-01 root mount is at unsafe utilization",
                evidence_ids=evidence_ids,
                tool_calls_used=context.view.diagnostic_tool_calls_used,
            ),
            Diagnosis(
                ticket_id=ticket.id,
                root_cause="root disk exhaustion on FILE-SERVER-01",
                confidence=1.0,
                evidence_ids=evidence_ids,
                alternatives_considered=["SMB service outage", "network path failure"],
                needs_escalation=False,
            ),
            RemediationPlan(
                action="Delete at most 10 GiB of simulator-designated temporary files",
                target_asset_id=FILE_SERVER_ID,
                tool_name="delete_temp_files",
                risk_level=RiskLevel.MEDIUM,
                expected_result="Root-mount utilization falls below 90 percent",
                rollback_plan="Deletion is irreversible; escalate if cleanup is uncertain",
                evidence_ids=evidence_ids,
            ),
            "delete_temp_files",
            {"asset_id": str(FILE_SERVER_ID), "max_bytes": TEN_GIB},
            {"before_used_bytes": usage.used_bytes},
        )

    def write_succeeded(self, result: BaseModel) -> bool:
        parsed = DeleteTempFilesResult.model_validate(result)
        return (
            parsed.success
            and parsed.error is None
            and parsed.deleted_files > 0
            and parsed.reclaimed_bytes > 0
            and parsed.reclaimed_bytes <= TEN_GIB
        )

    async def verify(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
    ) -> VerificationResult | None:
        evidence = await service._diagnostic(
            context,
            "check_disk_usage",
            {"asset_id": str(FILE_SERVER_ID), "mount": "/"},
            AgentRole.VERIFIER,
            "Freshly measure root-mount utilization after cleanup",
        )
        if evidence is None:
            return None
        usage = CheckDiskUsageResult.model_validate(evidence.data)
        before_used = context.strategy_state.get("before_used_bytes")
        success = (
            service._coherent_verification(context, [evidence])
            and usage.error is None
            and usage.mount == "/"
            and usage.utilization_percent < 90.0
            and isinstance(before_used, int)
            and not isinstance(before_used, bool)
            and usage.used_bytes < before_used
        )
        return _verification(
            success,
            ["check_disk_usage"],
            [evidence],
            "Disk utilization did not fall below 90 percent with fresh evidence",
        )


class _HighCpuStrategy:
    family = FaultFamily.HIGH_CPU
    category = IncidentCategory.HIGH_RESOURCE_USAGE
    incident_asset_id = INTRANET_WEB_ID
    triage_reason = "Ticket classified as a sustained high-CPU incident"

    async def prepare(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
        ticket: Ticket,
    ) -> _ActionProposal | None:
        observations = await _collect(
            service,
            context,
            (
                ("get_asset", {"asset_id": str(INTRANET_WEB_ID)}, "Read web server inventory"),
                (
                    "query_system_metrics",
                    {"asset_id": str(INTRANET_WEB_ID)},
                    "Collect current CPU and process evidence",
                ),
                (
                    "get_recent_events",
                    {"asset_id": str(INTRANET_WEB_ID), "limit": 20},
                    "Read recent web server events",
                ),
                (
                    "search_runbooks",
                    {"query": "high CPU slow application process", "limit": 3},
                    "Retrieve cited high-CPU guidance as untrusted evidence",
                ),
            ),
        )
        if observations is None:
            return None
        asset = GetAssetResult.model_validate(observations[0].data)
        metrics = QuerySystemMetricsResult.model_validate(observations[1].data)
        events = GetRecentEventsResult.model_validate(observations[2].data)
        runbooks = SearchRunbooksResult.model_validate(observations[3].data)
        named_in_metrics = any(
            item.casefold().startswith("intranet-worker (") for item in metrics.top_processes
        )
        supported = (
            asset.found
            and asset.asset is not None
            and metrics.error is None
            and metrics.cpu_percent >= 90.0
            and named_in_metrics
            and _has_threshold_event(
                events,
                "high_cpu",
                fixed_metadata={"process_name": "intranet-worker"},
                numeric_key="cpu_percent",
                minimum=90.0,
            )
            and _has_runbook(runbooks, "RB-CPU-001")
        )
        if not supported:
            service._escalate(context, "High CPU was not confirmed by coherent process evidence")
            return None
        evidence_ids = _evidence_ids(context)
        return _ActionProposal(
            InvestigationResult(
                ticket_id=ticket.id,
                hypothesis="intranet-worker is the evidenced source of sustained high CPU",
                evidence_ids=evidence_ids,
                tool_calls_used=context.view.diagnostic_tool_calls_used,
            ),
            Diagnosis(
                ticket_id=ticket.id,
                root_cause="runaway intranet-worker process on INTRANET-WEB-01",
                confidence=1.0,
                evidence_ids=evidence_ids,
                alternatives_considered=["memory pressure", "network latency"],
                needs_escalation=False,
            ),
            RemediationPlan(
                action="Restart the evidenced intranet-worker process once",
                target_asset_id=INTRANET_WEB_ID,
                tool_name="restart_process",
                risk_level=RiskLevel.MEDIUM,
                expected_result="Fresh CPU utilization falls below 80 percent",
                rollback_plan="No automatic rollback; escalate if fresh metrics remain elevated",
                evidence_ids=evidence_ids,
            ),
            "restart_process",
            {"asset_id": str(INTRANET_WEB_ID), "process_name": "intranet-worker"},
        )

    def write_succeeded(self, result: BaseModel) -> bool:
        parsed = RestartProcessResult.model_validate(result)
        return (
            parsed.success
            and parsed.error is None
            and parsed.process_name.casefold() == "intranet-worker"
            and parsed.previous_pid is not None
            and parsed.new_pid is not None
            and parsed.previous_pid != parsed.new_pid
        )

    async def verify(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
    ) -> VerificationResult | None:
        evidence = await service._diagnostic(
            context,
            "query_system_metrics",
            {"asset_id": str(INTRANET_WEB_ID)},
            AgentRole.VERIFIER,
            "Freshly collect CPU metrics after the process restart",
        )
        if evidence is None:
            return None
        metrics = QuerySystemMetricsResult.model_validate(evidence.data)
        success = (
            service._coherent_verification(context, [evidence])
            and metrics.error is None
            and metrics.cpu_percent < 80.0
        )
        return _verification(
            success,
            ["query_system_metrics"],
            [evidence],
            "CPU utilization remained at or above 80 percent",
        )


class _UnreachableDnsStrategy:
    family = FaultFamily.DNS_SERVER_UNREACHABLE
    category = IncidentCategory.DNS_FAILURE
    incident_asset_id = DNS_ASSET_ID
    triage_reason = "Ticket classified as an unreachable DNS service incident"

    async def prepare(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
        ticket: Ticket,
    ) -> _ActionProposal | None:
        observations = await _collect(
            service,
            context,
            (
                ("get_asset", {"asset_id": str(DNS_ASSET_ID)}, "Read DNS server inventory"),
                (
                    "resolve_hostname",
                    {"hostname": SQL_HOSTNAME},
                    "Capture the resolver-unavailable failure",
                ),
                (
                    "check_service_status",
                    {"asset_id": str(DNS_ASSET_ID), "service_name": "dns"},
                    "Read DNS service state",
                ),
                (
                    "check_port",
                    {"asset_id": str(DNS_ASSET_ID), "port": 53},
                    "Check DNS port 53",
                ),
                (
                    "get_recent_events",
                    {"asset_id": str(DNS_ASSET_ID), "limit": 20},
                    "Read recent DNS server events",
                ),
                (
                    "search_runbooks",
                    {"query": "DNS service unreachable port 53 outage", "limit": 3},
                    "Retrieve cited DNS-service guidance as untrusted evidence",
                ),
            ),
        )
        if observations is None:
            return None
        asset = GetAssetResult.model_validate(observations[0].data)
        dns = ResolveHostnameResult.model_validate(observations[1].data)
        status = CheckServiceStatusResult.model_validate(observations[2].data)
        port = CheckPortResult.model_validate(observations[3].data)
        events = GetRecentEventsResult.model_validate(observations[4].data)
        runbooks = SearchRunbooksResult.model_validate(observations[5].data)
        supported = (
            asset.found
            and asset.asset is not None
            and not dns.resolved
            and dns.error is not None
            and dns.error.code == "simulator_unavailable"
            and status.error is None
            and status.exists
            and status.state in {ServiceState.UNREACHABLE, ServiceState.STOPPED}
            and port.error is None
            and not port.reachable
            and _has_event_metadata(
                events,
                "dns_service_unreachable",
                {"service_name": "dns", "port": 53},
            )
            and _has_runbook(runbooks, "RB-DNS-002")
        )
        if not supported:
            service._escalate(context, "DNS service outage was not confirmed by coherent evidence")
            return None
        evidence_ids = _evidence_ids(context)
        return _ActionProposal(
            InvestigationResult(
                ticket_id=ticket.id,
                hypothesis="DNS service and port 53 are unreachable",
                evidence_ids=evidence_ids,
                tool_calls_used=context.view.diagnostic_tool_calls_used,
            ),
            Diagnosis(
                ticket_id=ticket.id,
                root_cause="DNS service unreachable on DNS-SERVER-01",
                confidence=1.0,
                evidence_ids=evidence_ids,
                alternatives_considered=["stale DNS record", "client-specific resolver failure"],
                needs_escalation=False,
            ),
            RemediationPlan(
                action="Restart the DNS service once",
                target_asset_id=DNS_ASSET_ID,
                tool_name="restart_service",
                risk_level=RiskLevel.MEDIUM,
                expected_result="Resolution, DNS service, and port 53 recover",
                rollback_plan="No automatic rollback; escalate if fresh checks fail",
                evidence_ids=evidence_ids,
            ),
            "restart_service",
            {"asset_id": str(DNS_ASSET_ID), "service_name": "dns"},
        )

    def write_succeeded(self, result: BaseModel) -> bool:
        parsed = RestartServiceResult.model_validate(result)
        return (
            parsed.success
            and parsed.error is None
            and parsed.previous_state in {ServiceState.UNREACHABLE, ServiceState.STOPPED}
            and parsed.new_state is ServiceState.RUNNING
        )

    async def verify(
        self,
        service: DeterministicWorkflowService,
        context: _RunContext,
    ) -> VerificationResult | None:
        evidence = await _collect_verification(
            service,
            context,
            (
                (
                    "resolve_hostname",
                    {"hostname": SQL_HOSTNAME},
                    "Freshly resolve an internal hostname",
                ),
                (
                    "check_service_status",
                    {"asset_id": str(DNS_ASSET_ID), "service_name": "dns"},
                    "Freshly check DNS service state",
                ),
                (
                    "check_port",
                    {"asset_id": str(DNS_ASSET_ID), "port": 53},
                    "Freshly check DNS port 53",
                ),
            ),
        )
        if evidence is None:
            return None
        dns = ResolveHostnameResult.model_validate(evidence[0].data)
        status = CheckServiceStatusResult.model_validate(evidence[1].data)
        port = CheckPortResult.model_validate(evidence[2].data)
        success = (
            service._coherent_verification(context, evidence)
            and dns.error is None
            and dns.resolved
            and dns.ip_address == ip_address("10.20.0.10")
            and status.error is None
            and status.exists
            and status.state is ServiceState.RUNNING
            and port.error is None
            and port.reachable
        )
        return _verification(
            success,
            ["resolve_hostname", "check_service_status", "check_port"],
            evidence,
            "DNS resolution, service, and port did not recover in one coherent snapshot",
        )


class StaleDnsWorkflow:
    """Compatibility facade preserving the original stale-DNS public surface."""

    def __init__(
        self,
        gateway: ToolGateway,
        *,
        clock: Callable[[], datetime],
        limits: WorkflowRunLimits | None = None,
        transition_observer: TransitionObserver | None = None,
    ) -> None:
        self._service = DeterministicWorkflowService(
            gateway,
            clock=clock,
            limits=limits,
            transition_observer=transition_observer,
        )
        self.gateway = gateway
        self.clock = clock
        self.limits = self._service.limits
        self.transition_observer = transition_observer

    async def prepare(self, ticket: Ticket) -> WorkflowRun:
        return await self._service.prepare(ticket, FaultFamily.STALE_DNS_RECORD)

    async def complete(self, ticket_id: UUID) -> WorkflowRun:
        return await self._service.complete(ticket_id, FaultFamily.STALE_DNS_RECORD)

    def get(self, ticket_id: UUID) -> WorkflowRun:
        return self._service.get(ticket_id, FaultFamily.STALE_DNS_RECORD)


async def _collect(
    service: DeterministicWorkflowService,
    context: _RunContext,
    calls: tuple[tuple[str, JsonObject, str], ...],
) -> list[EvidenceRecord] | None:
    evidence: list[EvidenceRecord] = []
    for tool_name, payload, summary in calls:
        observation = await service._diagnostic(
            context,
            tool_name,
            payload,
            AgentRole.INVESTIGATOR,
            summary,
        )
        if observation is None:
            return None
        evidence.append(observation)
    return evidence


async def _collect_verification(
    service: DeterministicWorkflowService,
    context: _RunContext,
    calls: tuple[tuple[str, JsonObject, str], ...],
) -> list[EvidenceRecord] | None:
    evidence: list[EvidenceRecord] = []
    for tool_name, payload, summary in calls:
        observation = await service._diagnostic(
            context,
            tool_name,
            payload,
            AgentRole.VERIFIER,
            summary,
        )
        if observation is None:
            return None
        evidence.append(observation)
    return evidence


def _has_runbook(result: SearchRunbooksResult, runbook_id: str) -> bool:
    return result.error is None and any(match.runbook_id == runbook_id for match in result.matches)


def _has_event_metadata(
    result: GetRecentEventsResult,
    event_type: str,
    expected_metadata: JsonObject,
) -> bool:
    return result.error is None and any(
        event.event_type == event_type
        and all(event.metadata.get(key) == value for key, value in expected_metadata.items())
        for event in result.events
    )


def _has_threshold_event(
    result: GetRecentEventsResult,
    event_type: str,
    *,
    fixed_metadata: JsonObject,
    numeric_key: str,
    minimum: float,
) -> bool:
    if result.error is not None:
        return False
    for event in result.events:
        value = event.metadata.get(numeric_key)
        if (
            event.event_type == event_type
            and all(event.metadata.get(key) == item for key, item in fixed_metadata.items())
            and isinstance(value, int | float)
            and not isinstance(value, bool)
            and value >= minimum
        ):
            return True
    return False


def _evidence_ids(context: _RunContext) -> list[UUID]:
    return [item.id for item in context.view.evidence]


def _verification(
    success: bool,
    checks: list[str],
    evidence: list[EvidenceRecord],
    unresolved: str,
) -> VerificationResult:
    return VerificationResult(
        success=success,
        checks_performed=checks,
        evidence_ids=[item.id for item in evidence],
        unresolved_conditions=[] if success else [unresolved],
        recommendation="resolve ticket" if success else "escalate for manual investigation",
    )


def _result_payload(result: BaseModel) -> JsonObject:
    return result.model_dump(mode="json")
