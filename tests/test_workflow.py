from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from backend.models import TicketStatus
from backend.workflow import (
    IllegalTransitionError,
    IncidentWorkflow,
    InvalidTransitionInputError,
    MissingTransitionPreconditionError,
    StaleWorkflowRevisionError,
    TransitionPrecondition,
    UnauthorizedWorkflowActorError,
    WorkflowActor,
    WorkflowActorKind,
)


class DeterministicClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 7, 26, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        result = self.current
        self.current += timedelta(seconds=1)
        return result


def actor(kind: WorkflowActorKind) -> WorkflowActor:
    return WorkflowActor(actor_id=f"{kind.value}-actor", kind=kind)


def test_happy_path_records_immutable_monotonic_events() -> None:
    ticket_id = uuid4()
    workflow = IncidentWorkflow(ticket_id=ticket_id, clock=DeterministicClock())
    path = (
        (
            TicketStatus.TRIAGED,
            WorkflowActorKind.TRIAGE,
            TransitionPrecondition.TRIAGE_COMPLETE,
        ),
        (
            TicketStatus.INVESTIGATING,
            WorkflowActorKind.INVESTIGATOR,
            TransitionPrecondition.TRIAGE_COMPLETE,
        ),
        (
            TicketStatus.DIAGNOSED,
            WorkflowActorKind.INVESTIGATOR,
            TransitionPrecondition.DIAGNOSIS_COMPLETE,
        ),
        (
            TicketStatus.AWAITING_APPROVAL,
            WorkflowActorKind.REMEDIATION_PLANNER,
            TransitionPrecondition.REMEDIATION_PLAN_COMPLETE,
        ),
        (
            TicketStatus.APPROVED,
            WorkflowActorKind.HUMAN_REVIEWER,
            TransitionPrecondition.APPROVAL_GRANTED,
        ),
        (
            TicketStatus.REMEDIATING,
            WorkflowActorKind.APPLICATION,
            TransitionPrecondition.APPROVAL_CURRENT,
        ),
        (
            TicketStatus.VERIFYING,
            WorkflowActorKind.APPLICATION,
            TransitionPrecondition.REMEDIATION_RECORDED,
        ),
        (
            TicketStatus.RESOLVED,
            WorkflowActorKind.VERIFIER,
            TransitionPrecondition.FRESH_VERIFICATION_SUCCEEDED,
        ),
    )

    for revision, (status, kind, precondition) in enumerate(path, start=1):
        event = workflow.transition(
            new_status=status,
            actor=actor(kind),
            reason=f"Advance to {status.value}.",
            expected_revision=revision - 1,
            preconditions=frozenset({precondition}),
        )
        assert event.ticket_id == ticket_id
        assert event.revision == revision
        assert event.new_status is status

    assert workflow.status is TicketStatus.RESOLVED
    assert workflow.revision == len(path)
    assert tuple(event.revision for event in workflow.events) == tuple(range(1, len(path) + 1))
    assert workflow.events[1].timestamp - workflow.events[0].timestamp == timedelta(seconds=1)
    with pytest.raises(FrozenInstanceError):
        workflow.events[0].reason = "changed"  # type: ignore[misc]


def test_illegal_transition_does_not_change_state() -> None:
    workflow = IncidentWorkflow(ticket_id=uuid4(), clock=DeterministicClock())

    with pytest.raises(IllegalTransitionError, match="not allowed"):
        workflow.transition(
            new_status=TicketStatus.RESOLVED,
            actor=actor(WorkflowActorKind.APPLICATION),
            reason="Skip all required work.",
            expected_revision=0,
            preconditions=frozenset(),
        )

    assert workflow.status is TicketStatus.NEW
    assert workflow.revision == 0
    assert workflow.events == ()


def test_stale_revision_is_rejected_before_second_transition() -> None:
    workflow = IncidentWorkflow(ticket_id=uuid4(), clock=DeterministicClock())
    workflow.transition(
        new_status=TicketStatus.TRIAGED,
        actor=actor(WorkflowActorKind.TRIAGE),
        reason="Triage artifact validated.",
        expected_revision=0,
        preconditions=frozenset({TransitionPrecondition.TRIAGE_COMPLETE}),
    )

    with pytest.raises(StaleWorkflowRevisionError, match="current revision is 1"):
        workflow.transition(
            new_status=TicketStatus.INVESTIGATING,
            actor=actor(WorkflowActorKind.INVESTIGATOR),
            reason="Begin investigation.",
            expected_revision=0,
            preconditions=frozenset({TransitionPrecondition.TRIAGE_COMPLETE}),
        )

    assert workflow.status is TicketStatus.TRIAGED
    assert workflow.revision == 1


def test_missing_reason_and_precondition_are_typed_failures() -> None:
    workflow = IncidentWorkflow(ticket_id=uuid4(), clock=DeterministicClock())

    with pytest.raises(InvalidTransitionInputError, match="reason"):
        workflow.transition(
            new_status=TicketStatus.TRIAGED,
            actor=actor(WorkflowActorKind.TRIAGE),
            reason=" ",
            expected_revision=0,
            preconditions=frozenset({TransitionPrecondition.TRIAGE_COMPLETE}),
        )

    with pytest.raises(MissingTransitionPreconditionError) as caught:
        workflow.transition(
            new_status=TicketStatus.TRIAGED,
            actor=actor(WorkflowActorKind.TRIAGE),
            reason="Triage finished.",
            expected_revision=0,
            preconditions=frozenset(),
        )

    assert caught.value.missing == frozenset({"triage_complete"})
    assert workflow.revision == 0


def test_wrong_actor_is_rejected() -> None:
    workflow = IncidentWorkflow(ticket_id=uuid4(), clock=DeterministicClock())

    with pytest.raises(UnauthorizedWorkflowActorError, match="cannot transition"):
        workflow.transition(
            new_status=TicketStatus.TRIAGED,
            actor=actor(WorkflowActorKind.APPLICATION),
            reason="Application cannot invent triage.",
            expected_revision=0,
            preconditions=frozenset({TransitionPrecondition.TRIAGE_COMPLETE}),
        )


def test_return_escalation_and_failure_paths_are_explicit() -> None:
    clock = DeterministicClock()
    diagnosed = IncidentWorkflow(
        ticket_id=uuid4(),
        clock=clock,
        status=TicketStatus.DIAGNOSED,
        revision=4,
    )
    returned = diagnosed.transition(
        new_status=TicketStatus.INVESTIGATING,
        actor=actor(WorkflowActorKind.INVESTIGATOR),
        reason="Evidence conflicts; gather fresh diagnostics.",
        expected_revision=4,
        preconditions=frozenset({TransitionPrecondition.MORE_EVIDENCE_REQUIRED}),
    )
    assert returned.new_status is TicketStatus.INVESTIGATING

    awaiting = IncidentWorkflow(
        ticket_id=uuid4(),
        clock=clock,
        status=TicketStatus.AWAITING_APPROVAL,
        revision=5,
    )
    escalated = awaiting.transition(
        new_status=TicketStatus.ESCALATED,
        actor=actor(WorkflowActorKind.HUMAN_REVIEWER),
        reason="Approval was rejected.",
        expected_revision=5,
        preconditions=frozenset({TransitionPrecondition.ESCALATION_REQUIRED}),
    )
    assert escalated.new_status is TicketStatus.ESCALATED

    failed = IncidentWorkflow(ticket_id=uuid4(), clock=clock)
    failure = failed.transition(
        new_status=TicketStatus.FAILED,
        actor=actor(WorkflowActorKind.APPLICATION),
        reason="Unrecoverable workflow storage failure.",
        expected_revision=0,
        preconditions=frozenset({TransitionPrecondition.UNRECOVERABLE_APPLICATION_FAILURE}),
    )
    assert failure.new_status is TicketStatus.FAILED
