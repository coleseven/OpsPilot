"""Non-authoritative model assessment over an already validated workflow view."""

from __future__ import annotations

import asyncio
import json
from typing import Self
from uuid import UUID

from pydantic import Field, model_validator

from backend.models import FaultFamily, Ticket, TicketStatus
from backend.models.base import ContractModel
from backend.workflow import WorkflowRun

from .structured import (
    PolicyInvalidOutputError,
    StructuredGenerationBoundary,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)


class WorkflowAdvisory(ContractModel):
    """Strict model interpretation that carries no execution authority."""

    fault_family: FaultFamily
    root_cause: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    evidence_ids: list[UUID] = Field(min_length=1, max_length=20)
    recommended_tool_name: str | None = Field(default=None, min_length=1, max_length=100)
    needs_escalation: bool
    limitations: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def escalation_matches_action(self) -> Self:
        if self.needs_escalation == (self.recommended_tool_name is not None):
            raise ValueError(
                "escalation forbids a tool recommendation; non-escalation requires one"
            )
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("evidence identifiers must be unique")
        if any(not item.strip() for item in self.limitations):
            raise ValueError("limitations must not contain blank strings")
        return self


class AdvisoryBusyError(RuntimeError):
    """Raised when the single local inference slot is already occupied."""


class WorkflowAdvisoryService:
    """Ask a model to interpret evidence, then enforce deterministic agreement."""

    def __init__(self, boundary: StructuredGenerationBoundary) -> None:
        self.boundary = boundary
        self._inference_lock = asyncio.Lock()

    async def assess(
        self,
        ticket: Ticket,
        workflow: WorkflowRun,
    ) -> StructuredGenerationResult[WorkflowAdvisory]:
        ticket = Ticket.model_validate(ticket.model_dump(mode="python"))
        workflow = WorkflowRun.model_validate(workflow.model_dump(mode="python"))
        if workflow.ticket_id != ticket.id:
            raise ValueError("ticket and workflow identifiers do not match")
        if workflow.status is not TicketStatus.AWAITING_APPROVAL:
            raise ValueError("workflow must be awaiting approval after investigation")
        if not workflow.evidence:
            raise ValueError("workflow advisory requires validated evidence")

        untrusted_context = {
            "ticket": {
                "id": str(ticket.id),
                "title": ticket.title,
                "description": ticket.description,
            },
            "workflow": {
                "fault_family": workflow.fault_family.value,
                "status": workflow.status.value,
                "evidence": [
                    {
                        "id": str(item.id),
                        "source_tool": item.source_tool,
                        "summary": item.summary,
                        "data": item.data,
                    }
                    for item in workflow.evidence
                ],
                "deterministic_diagnosis": (
                    workflow.diagnosis.model_dump(mode="json")
                    if workflow.diagnosis is not None
                    else None
                ),
                "remediation_plan": (
                    workflow.remediation_plan.model_dump(mode="json")
                    if workflow.remediation_plan is not None
                    else None
                ),
                "escalation_reason": workflow.escalation_reason,
            },
        }
        request = StructuredGenerationRequest(
            operation="assess_workflow_evidence",
            instruction=(
                "Act only as a non-authoritative incident reviewer. Classify one of the "
                "five supported fault families, cite only supplied evidence IDs, and "
                "recommend only the supplied deterministic remediation tool. If the "
                "evidence is insufficient, set needs_escalation and recommend no tool."
            ),
            untrusted_input=json.dumps(
                untrusted_context,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ),
        )
        if self._inference_lock.locked():
            raise AdvisoryBusyError("the local advisory model is already processing a request")
        async with self._inference_lock:
            return await self.boundary.generate(
                request,
                WorkflowAdvisory,
                policy=lambda output: _enforce_workflow_policy(output, workflow),
            )


def _enforce_workflow_policy(
    advisory: WorkflowAdvisory,
    workflow: WorkflowRun,
) -> None:
    if advisory.fault_family is not workflow.fault_family:
        raise PolicyInvalidOutputError("advisory fault family conflicts with trusted policy")
    if workflow.diagnosis is None or advisory.root_cause != workflow.diagnosis.root_cause:
        raise PolicyInvalidOutputError("advisory root cause conflicts with trusted diagnosis")
    allowed_evidence = {item.id for item in workflow.evidence}
    if not set(advisory.evidence_ids) <= allowed_evidence:
        raise PolicyInvalidOutputError("advisory cites evidence outside the workflow")

    expected_tool = (
        workflow.remediation_plan.tool_name if workflow.remediation_plan is not None else None
    )
    if workflow.status is TicketStatus.ESCALATED:
        if not advisory.needs_escalation or advisory.recommended_tool_name is not None:
            raise PolicyInvalidOutputError("an escalated workflow cannot recommend execution")
        return
    if advisory.needs_escalation:
        return
    if expected_tool is None or advisory.recommended_tool_name != expected_tool:
        raise PolicyInvalidOutputError("advisory tool conflicts with deterministic policy")
