"""Typed failures raised by the deterministic incident workflow."""

from __future__ import annotations


class WorkflowTransitionError(RuntimeError):
    """Base class for transition failures that leave workflow state unchanged."""


class InvalidTransitionInputError(WorkflowTransitionError):
    """A transition input is missing or has the wrong strict type."""


class IllegalTransitionError(WorkflowTransitionError):
    """The requested status edge is absent from the explicit transition table."""


class StaleWorkflowRevisionError(WorkflowTransitionError):
    """The caller made a decision from an obsolete workflow snapshot."""


class UnauthorizedWorkflowActorError(WorkflowTransitionError):
    """The actor kind is not authorized for the requested transition."""


class MissingTransitionPreconditionError(WorkflowTransitionError):
    """One or more required validated artifacts or decisions are absent."""

    def __init__(self, missing: frozenset[str]) -> None:
        self.missing = missing
        super().__init__(f"missing transition preconditions: {', '.join(sorted(missing))}")


class WorkflowExecutionError(RuntimeError):
    """Base class for orchestration failures outside a status transition."""


class WorkflowRunNotFoundError(WorkflowExecutionError):
    """No in-memory run exists for the requested ticket."""


class WorkflowNotReadyError(WorkflowExecutionError):
    """The workflow has not reached the required boundary."""


class UnsupportedWorkflowError(WorkflowExecutionError):
    """The deterministic workflow does not support the supplied incident."""
