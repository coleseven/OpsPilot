"""Authenticated human-decision boundary for pending tool approvals."""

from __future__ import annotations

import secrets
from collections.abc import Iterator, Mapping
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import ValidationError

from backend.api.approval_schemas import (
    ApprovalDecisionRequest,
    ApprovalResponse,
    ApproverIdentity,
)
from backend.models import ApprovalRecord
from backend.tools.approval import ApprovalGate
from backend.tools.exceptions import ApprovalNotFoundError, InvalidApprovalError

approval_router = APIRouter(prefix="/api/approvals", tags=["approvals"])


def get_approval_gate(request: Request) -> Iterator[ApprovalGate]:
    """Yield one approval authority, transaction-scoped when durable."""

    gate = getattr(request.app.state, "approval_gate", None)
    if isinstance(gate, ApprovalGate):
        yield gate
        return

    session_factory = getattr(request.app.state, "approval_session_factory", None)
    if session_factory is not None:
        from backend.database import SQLAlchemyApprovalStore, session_scope

        with session_scope(session_factory) as session:
            yield ApprovalGate(store=SQLAlchemyApprovalStore(session))
        return

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={
            "code": "approval_unavailable",
            "message": "Approval service is unavailable",
        },
    )


def get_authenticated_approver(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> ApproverIdentity:
    """Authenticate a bearer token against trusted application state."""

    credentials = _bearer_credentials(authorization)
    raw_tokens = getattr(request.app.state, "approver_tokens", None)
    if not isinstance(raw_tokens, Mapping):
        raise _unauthorized()

    for candidate, raw_identity in raw_tokens.items():
        if (
            isinstance(candidate, str)
            and len(candidate) >= 16
            and secrets.compare_digest(candidate, credentials)
        ):
            try:
                return _parse_identity(raw_identity)
            except (TypeError, ValueError, ValidationError) as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={
                        "code": "approval_auth_misconfigured",
                        "message": "Approval authentication is misconfigured",
                    },
                ) from exc
    raise _unauthorized()


@approval_router.get("/{approval_id}", response_model=ApprovalResponse)
def get_approval(
    approval_id: UUID,
    gate: Annotated[ApprovalGate, Depends(get_approval_gate)],
    approver: Annotated[ApproverIdentity, Depends(get_authenticated_approver)],
) -> ApprovalRecord:
    """Return one approval to an authenticated human reviewer."""

    del approver
    return _get_or_404(gate, approval_id)


@approval_router.post("/{approval_id}/approve", response_model=ApprovalResponse)
def approve(
    approval_id: UUID,
    payload: ApprovalDecisionRequest,
    gate: Annotated[ApprovalGate, Depends(get_approval_gate)],
    approver: Annotated[ApproverIdentity, Depends(get_authenticated_approver)],
) -> ApprovalRecord:
    """Approve with identity and authority sourced only from authentication."""

    del payload
    try:
        return gate.approve(
            approval_id,
            approved_by=approver.actor_id,
            approver_level=approver.approval_level,
        )
    except ApprovalNotFoundError as exc:
        raise _not_found(approval_id) from exc
    except InvalidApprovalError as exc:
        raise _conflict(str(exc)) from exc


@approval_router.post("/{approval_id}/reject", response_model=ApprovalResponse)
def reject(
    approval_id: UUID,
    payload: ApprovalDecisionRequest,
    gate: Annotated[ApprovalGate, Depends(get_approval_gate)],
    approver: Annotated[ApproverIdentity, Depends(get_authenticated_approver)],
) -> ApprovalRecord:
    """Reject a pending approval as the authenticated human reviewer."""

    del payload
    try:
        return gate.reject(approval_id, rejected_by=approver.actor_id)
    except ApprovalNotFoundError as exc:
        raise _not_found(approval_id) from exc
    except InvalidApprovalError as exc:
        raise _conflict(str(exc)) from exc


def _get_or_404(gate: ApprovalGate, approval_id: UUID) -> ApprovalRecord:
    try:
        return gate.get(approval_id)
    except ApprovalNotFoundError as exc:
        raise _not_found(approval_id) from exc


def _parse_identity(raw_identity: Any) -> ApproverIdentity:
    if isinstance(raw_identity, ApproverIdentity):
        return raw_identity
    if isinstance(raw_identity, tuple) and len(raw_identity) == 2:
        return ApproverIdentity(
            actor_id=raw_identity[0],
            approval_level=raw_identity[1],
        )
    return ApproverIdentity.model_validate(raw_identity)


def _bearer_credentials(authorization: str | None) -> str:
    if authorization is None:
        raise _unauthorized()
    scheme, separator, credentials = authorization.partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not credentials
        or credentials != credentials.strip()
        or any(character.isspace() for character in credentials)
    ):
        raise _unauthorized()
    return credentials


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": "Bearer"},
        detail={
            "code": "unauthorized",
            "message": "A valid approver bearer token is required",
        },
    )


def _not_found(approval_id: UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "code": "approval_not_found",
            "message": f"Approval '{approval_id}' was not found",
        },
    )


def _conflict(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "approval_conflict",
            "message": message,
        },
    )
