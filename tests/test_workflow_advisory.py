"""Model advice remains bounded by trusted deterministic workflow artifacts."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from backend.api.approval_schemas import ApproverIdentity
from backend.config import Settings
from backend.main import create_app
from backend.models import ApprovalLevel, FaultFamily, Ticket, TicketStatus
from backend.providers import (
    AdvisoryBusyError,
    ProviderGenerationRequest,
    ProviderGenerationResponse,
    StructuredGenerationBoundary,
    WorkflowAdvisoryService,
)
from backend.tools import ApprovalGate, ToolGateway
from backend.workflow import DeterministicWorkflowService, WorkflowRun
from simulator import Simulator
from simulator.core import TICKET_IDS
from tests.api_client import ApiClient

TICKET_ID = TICKET_IDS[FaultFamily.STALE_DNS_RECORD.value]
ADVISORY_TOKEN = "local-advisory-reviewer-token"


class ScriptedProvider:
    def __init__(self, response: dict[str, object]) -> None:
        self.response = response
        self.requests: list[ProviderGenerationRequest] = []

    async def generate(
        self,
        request: ProviderGenerationRequest,
    ) -> ProviderGenerationResponse:
        self.requests.append(request)
        return ProviderGenerationResponse(content=json.dumps(self.response))


def run[ResultT](coroutine: Coroutine[Any, Any, ResultT]) -> ResultT:
    return asyncio.run(coroutine)


def _prepared() -> tuple[Ticket, WorkflowRun]:
    simulator = Simulator()
    simulator.inject_fault(FaultFamily.STALE_DNS_RECORD.value)
    service = DeterministicWorkflowService(
        ToolGateway(simulator, approvals=ApprovalGate()),
        clock=lambda: datetime(2026, 7, 27, tzinfo=UTC),
    )
    ticket = Ticket.model_validate(simulator.tickets[TICKET_ID])
    return ticket, run(service.prepare(ticket, FaultFamily.STALE_DNS_RECORD))


def _valid_response(workflow: WorkflowRun) -> dict[str, object]:
    evidence = workflow.evidence
    assert workflow.diagnosis is not None
    return {
        "fault_family": "stale_dns_record",
        "root_cause": workflow.diagnosis.root_cause,
        "confidence": 1.0,
        "evidence_ids": [str(item.id) for item in evidence],
        "recommended_tool_name": "update_dns_record",
        "needs_escalation": False,
        "limitations": ["Advice cannot authorize or execute the remediation."],
    }


def test_valid_advisory_cites_real_evidence_but_has_no_execution_authority() -> None:
    ticket, workflow = _prepared()
    provider = ScriptedProvider(_valid_response(workflow))
    result = run(
        WorkflowAdvisoryService(StructuredGenerationBoundary(provider)).assess(ticket, workflow)
    )

    assert result.status == "success"
    assert result.output is not None
    assert result.output.recommended_tool_name == "update_dns_record"
    assert workflow.approval_id is not None
    assert len(provider.requests) == 1
    sent = provider.requests[0]
    assert "untrusted incident data" not in sent.instruction.lower()
    assert "Ignore" not in sent.instruction
    assert ticket.description in sent.untrusted_input


def test_wrong_family_or_tool_is_rejected_by_deterministic_policy() -> None:
    ticket, workflow = _prepared()
    for update in (
        {"fault_family": "high_cpu"},
        {"recommended_tool_name": "restart_service"},
        {"root_cause": "an unsupported model-only explanation"},
    ):
        response = _valid_response(workflow) | update
        result = run(
            WorkflowAdvisoryService(
                StructuredGenerationBoundary(ScriptedProvider(response))
            ).assess(ticket, workflow)
        )

        assert result.status == "escalate"
        assert result.escalation is not None
        assert result.escalation.last_error_code == "policy_invalid_output"


def test_forged_evidence_identifier_is_rejected() -> None:
    ticket, workflow = _prepared()
    response = _valid_response(workflow)
    response["evidence_ids"] = [str(UUID("40000000-0000-4000-8000-999999999999"))]
    result = run(
        WorkflowAdvisoryService(StructuredGenerationBoundary(ScriptedProvider(response))).assess(
            ticket, workflow
        )
    )

    assert result.status == "escalate"
    assert result.escalation is not None
    assert result.escalation.last_error_code == "policy_invalid_output"


def test_terminal_workflow_is_not_sent_to_model() -> None:
    ticket, workflow = _prepared()
    escalated = workflow.model_copy(
        update={
            "status": TicketStatus.ESCALATED,
            "escalation_reason": "Operator reconciliation is required",
        }
    )
    with pytest.raises(ValueError, match="awaiting approval"):
        run(
            WorkflowAdvisoryService(
                StructuredGenerationBoundary(ScriptedProvider(_valid_response(workflow)))
            ).assess(ticket, escalated)
        )


def test_advisory_endpoint_is_disabled_by_default() -> None:
    simulator = Simulator()
    simulator.inject_fault(FaultFamily.STALE_DNS_RECORD.value)
    client = ApiClient(
        create_app(
            settings=Settings(),
            simulator=simulator,
            approver_tokens={
                ADVISORY_TOKEN: ApproverIdentity(
                    actor_id="advisory-reviewer@example.test",
                    approval_level=ApprovalLevel.ADMIN,
                )
            },
        )
    )
    prepared = client.post(f"/api/workflows/{TICKET_ID}/prepare", json={})

    response = client.post(
        f"/api/workflows/{TICKET_ID}/advisory",
        headers={"Authorization": f"Bearer {ADVISORY_TOKEN}"},
        json={},
    )

    assert prepared.status_code == 200
    assert response.status_code == 503
    assert response.json()["code"] == "model_advisory_unavailable"


def test_advisory_endpoint_uses_injected_provider_without_execution_authority() -> None:
    simulator = Simulator()
    simulator.inject_fault(FaultFamily.STALE_DNS_RECORD.value)
    provider = ScriptedProvider({})
    advisory = WorkflowAdvisoryService(StructuredGenerationBoundary(provider))
    client = ApiClient(
        create_app(
            settings=Settings(),
            simulator=simulator,
            workflow_advisory_service=advisory,
            approver_tokens={
                ADVISORY_TOKEN: ApproverIdentity(
                    actor_id="advisory-reviewer@example.test",
                    approval_level=ApprovalLevel.ADMIN,
                )
            },
        )
    )
    prepared = client.post(f"/api/workflows/{TICKET_ID}/prepare", json={})
    assert prepared.status_code == 200
    provider.response.update(
        {
            "fault_family": "stale_dns_record",
            "root_cause": prepared.json()["diagnosis"]["root_cause"],
            "confidence": 1.0,
            "evidence_ids": [item["id"] for item in prepared.json()["evidence"]],
            "recommended_tool_name": "update_dns_record",
            "needs_escalation": False,
            "limitations": ["Advice cannot authorize or execute remediation."],
        }
    )

    unauthorized = client.post(f"/api/workflows/{TICKET_ID}/advisory", json={})
    response = client.post(
        f"/api/workflows/{TICKET_ID}/advisory",
        headers={"Authorization": f"Bearer {ADVISORY_TOKEN}"},
        json={},
    )

    assert unauthorized.status_code == 401
    assert response.status_code == 200
    assert response.json()["status"] == "success"
    assert response.json()["output"]["recommended_tool_name"] == "update_dns_record"
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"
    assert prepared.json()["status"] == TicketStatus.AWAITING_APPROVAL


def test_service_rejects_concurrent_local_inference() -> None:
    ticket, workflow = _prepared()

    async def scenario() -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        class BlockingProvider:
            async def generate(
                self,
                request: ProviderGenerationRequest,
            ) -> ProviderGenerationResponse:
                del request
                started.set()
                await release.wait()
                return ProviderGenerationResponse(content=json.dumps(_valid_response(workflow)))

        service = WorkflowAdvisoryService(StructuredGenerationBoundary(BlockingProvider()))
        first = asyncio.create_task(service.assess(ticket, workflow))
        await started.wait()
        with pytest.raises(AdvisoryBusyError, match="already processing"):
            await service.assess(ticket, workflow)
        release.set()
        assert (await first).status == "success"

    run(scenario())
