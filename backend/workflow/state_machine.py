"""Explicit deterministic state machine for an OpsPilot incident."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from uuid import UUID

from backend.models import TicketStatus

from .errors import (
    IllegalTransitionError,
    InvalidTransitionInputError,
    MissingTransitionPreconditionError,
    StaleWorkflowRevisionError,
    UnauthorizedWorkflowActorError,
)


class WorkflowActorKind(StrEnum):
    """Identities allowed to make application-enforced workflow decisions."""

    TRIAGE = "triage"
    INVESTIGATOR = "investigator"
    REMEDIATION_PLANNER = "remediation_planner"
    VERIFIER = "verifier"
    HUMAN_REVIEWER = "human_reviewer"
    APPLICATION = "application"


class TransitionPrecondition(StrEnum):
    """Validated artifacts or decisions required at workflow boundaries."""

    TRIAGE_COMPLETE = "triage_complete"
    DIAGNOSIS_COMPLETE = "diagnosis_complete"
    REMEDIATION_PLAN_COMPLETE = "remediation_plan_complete"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_CURRENT = "approval_current"
    REMEDIATION_RECORDED = "remediation_recorded"
    FRESH_VERIFICATION_SUCCEEDED = "fresh_verification_succeeded"
    MORE_EVIDENCE_REQUIRED = "more_evidence_required"
    ESCALATION_REQUIRED = "escalation_required"
    UNRECOVERABLE_APPLICATION_FAILURE = "unrecoverable_application_failure"


@dataclass(frozen=True, slots=True)
class WorkflowActor:
    """Strict, immutable workflow actor identity."""

    actor_id: str
    kind: WorkflowActorKind

    def __post_init__(self) -> None:
        if type(self.actor_id) is not str or not self.actor_id.strip():
            raise InvalidTransitionInputError("actor_id must be a non-empty string")
        if not isinstance(self.kind, WorkflowActorKind):
            raise InvalidTransitionInputError("actor kind must be a WorkflowActorKind")
        object.__setattr__(self, "actor_id", self.actor_id.strip())


@dataclass(frozen=True, slots=True)
class WorkflowTransitionEvent:
    """Immutable audit evidence for one accepted state transition."""

    ticket_id: UUID
    old_status: TicketStatus
    new_status: TicketStatus
    actor: WorkflowActor
    reason: str
    revision: int
    timestamp: datetime


@dataclass(frozen=True, slots=True)
class TransitionRule:
    """Authorized actor kinds and required artifacts for one status edge."""

    actors: frozenset[WorkflowActorKind]
    preconditions: frozenset[TransitionPrecondition]


_APPLICATION = frozenset({WorkflowActorKind.APPLICATION})
_ESCALATION = frozenset({TransitionPrecondition.ESCALATION_REQUIRED})
_FAILURE = frozenset({TransitionPrecondition.UNRECOVERABLE_APPLICATION_FAILURE})

# This table is the complete policy. The main path is linear. The only return is
# DIAGNOSED -> INVESTIGATING for contradictory or insufficient evidence.
# Operational uncertainty, rejected/expired approval, remediation failure, and
# failed verification escalate. FAILED is reserved for unrecoverable application
# failures in the three architecture-approved early states.
TRANSITION_RULES: Mapping[tuple[TicketStatus, TicketStatus], TransitionRule] = MappingProxyType(
    {
        (TicketStatus.NEW, TicketStatus.TRIAGED): TransitionRule(
            frozenset({WorkflowActorKind.TRIAGE}),
            frozenset({TransitionPrecondition.TRIAGE_COMPLETE}),
        ),
        (TicketStatus.TRIAGED, TicketStatus.INVESTIGATING): TransitionRule(
            frozenset({WorkflowActorKind.INVESTIGATOR}),
            frozenset({TransitionPrecondition.TRIAGE_COMPLETE}),
        ),
        (TicketStatus.INVESTIGATING, TicketStatus.DIAGNOSED): TransitionRule(
            frozenset({WorkflowActorKind.INVESTIGATOR}),
            frozenset({TransitionPrecondition.DIAGNOSIS_COMPLETE}),
        ),
        (TicketStatus.DIAGNOSED, TicketStatus.AWAITING_APPROVAL): TransitionRule(
            frozenset({WorkflowActorKind.REMEDIATION_PLANNER}),
            frozenset({TransitionPrecondition.REMEDIATION_PLAN_COMPLETE}),
        ),
        (TicketStatus.AWAITING_APPROVAL, TicketStatus.APPROVED): TransitionRule(
            frozenset({WorkflowActorKind.HUMAN_REVIEWER}),
            frozenset({TransitionPrecondition.APPROVAL_GRANTED}),
        ),
        (TicketStatus.APPROVED, TicketStatus.REMEDIATING): TransitionRule(
            _APPLICATION,
            frozenset({TransitionPrecondition.APPROVAL_CURRENT}),
        ),
        (TicketStatus.REMEDIATING, TicketStatus.VERIFYING): TransitionRule(
            _APPLICATION,
            frozenset({TransitionPrecondition.REMEDIATION_RECORDED}),
        ),
        (TicketStatus.VERIFYING, TicketStatus.RESOLVED): TransitionRule(
            frozenset({WorkflowActorKind.VERIFIER}),
            frozenset({TransitionPrecondition.FRESH_VERIFICATION_SUCCEEDED}),
        ),
        (TicketStatus.DIAGNOSED, TicketStatus.INVESTIGATING): TransitionRule(
            frozenset(
                {
                    WorkflowActorKind.INVESTIGATOR,
                    WorkflowActorKind.REMEDIATION_PLANNER,
                }
            ),
            frozenset({TransitionPrecondition.MORE_EVIDENCE_REQUIRED}),
        ),
        (TicketStatus.INVESTIGATING, TicketStatus.ESCALATED): TransitionRule(
            frozenset({WorkflowActorKind.INVESTIGATOR, WorkflowActorKind.APPLICATION}),
            _ESCALATION,
        ),
        (TicketStatus.DIAGNOSED, TicketStatus.ESCALATED): TransitionRule(
            frozenset(
                {
                    WorkflowActorKind.INVESTIGATOR,
                    WorkflowActorKind.REMEDIATION_PLANNER,
                    WorkflowActorKind.APPLICATION,
                }
            ),
            _ESCALATION,
        ),
        (TicketStatus.AWAITING_APPROVAL, TicketStatus.ESCALATED): TransitionRule(
            frozenset(
                {
                    WorkflowActorKind.HUMAN_REVIEWER,
                    WorkflowActorKind.APPLICATION,
                }
            ),
            _ESCALATION,
        ),
        (TicketStatus.REMEDIATING, TicketStatus.ESCALATED): TransitionRule(
            _APPLICATION,
            _ESCALATION,
        ),
        (TicketStatus.VERIFYING, TicketStatus.ESCALATED): TransitionRule(
            frozenset({WorkflowActorKind.VERIFIER, WorkflowActorKind.APPLICATION}),
            _ESCALATION,
        ),
        (TicketStatus.NEW, TicketStatus.FAILED): TransitionRule(
            _APPLICATION,
            _FAILURE,
        ),
        (TicketStatus.TRIAGED, TicketStatus.FAILED): TransitionRule(
            _APPLICATION,
            _FAILURE,
        ),
        (TicketStatus.INVESTIGATING, TicketStatus.FAILED): TransitionRule(
            _APPLICATION,
            _FAILURE,
        ),
    }
)


class IncidentWorkflow:
    """Small stateful coordinator with optimistic revision enforcement."""

    def __init__(
        self,
        *,
        ticket_id: UUID,
        clock: Callable[[], datetime],
        status: TicketStatus = TicketStatus.NEW,
        revision: int = 0,
    ) -> None:
        if not isinstance(ticket_id, UUID):
            raise InvalidTransitionInputError("ticket_id must be a UUID")
        if not isinstance(status, TicketStatus):
            raise InvalidTransitionInputError("status must be a TicketStatus")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise InvalidTransitionInputError("revision must be a non-negative integer")
        if not callable(clock):
            raise InvalidTransitionInputError("clock must be callable")
        self._ticket_id = ticket_id
        self._status = status
        self._revision = revision
        self._clock = clock
        self._events: list[WorkflowTransitionEvent] = []

    @property
    def ticket_id(self) -> UUID:
        return self._ticket_id

    @property
    def status(self) -> TicketStatus:
        return self._status

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def events(self) -> tuple[WorkflowTransitionEvent, ...]:
        return tuple(self._events)

    def transition(
        self,
        *,
        new_status: TicketStatus,
        actor: WorkflowActor,
        reason: str,
        expected_revision: int,
        preconditions: frozenset[TransitionPrecondition],
    ) -> WorkflowTransitionEvent:
        """Validate and atomically apply one transition from the explicit table."""

        self._validate_inputs(
            new_status=new_status,
            actor=actor,
            reason=reason,
            expected_revision=expected_revision,
            preconditions=preconditions,
        )
        if expected_revision != self._revision:
            raise StaleWorkflowRevisionError(
                f"expected revision {expected_revision}, current revision is {self._revision}"
            )

        rule = TRANSITION_RULES.get((self._status, new_status))
        if rule is None:
            raise IllegalTransitionError(
                f"transition {self._status.value} -> {new_status.value} is not allowed"
            )
        if actor.kind not in rule.actors:
            raise UnauthorizedWorkflowActorError(
                f"{actor.kind.value} cannot transition {self._status.value} -> {new_status.value}"
            )
        missing = rule.preconditions - preconditions
        if missing:
            raise MissingTransitionPreconditionError(frozenset(item.value for item in missing))

        timestamp = self._clock()
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is None:
            raise InvalidTransitionInputError("clock must return a timezone-aware datetime")

        next_revision = self._revision + 1
        event = WorkflowTransitionEvent(
            ticket_id=self._ticket_id,
            old_status=self._status,
            new_status=new_status,
            actor=actor,
            reason=reason.strip(),
            revision=next_revision,
            timestamp=timestamp,
        )
        self._status = new_status
        self._revision = next_revision
        self._events.append(event)
        return event

    @staticmethod
    def _validate_inputs(
        *,
        new_status: TicketStatus,
        actor: WorkflowActor,
        reason: str,
        expected_revision: int,
        preconditions: frozenset[TransitionPrecondition],
    ) -> None:
        if not isinstance(new_status, TicketStatus):
            raise InvalidTransitionInputError("new_status must be a TicketStatus")
        if not isinstance(actor, WorkflowActor):
            raise InvalidTransitionInputError("actor must be a WorkflowActor")
        if type(reason) is not str or not reason.strip():
            raise InvalidTransitionInputError("reason must be a non-empty string")
        if (
            isinstance(expected_revision, bool)
            or not isinstance(expected_revision, int)
            or expected_revision < 0
        ):
            raise InvalidTransitionInputError("expected_revision must be a non-negative integer")
        if not isinstance(preconditions, frozenset) or any(
            not isinstance(item, TransitionPrecondition) for item in preconditions
        ):
            raise InvalidTransitionInputError(
                "preconditions must be a frozenset of TransitionPrecondition values"
            )
