"""Strict public contracts for human approval decisions."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from backend.models import ApprovalLevel, ApprovalRecord
from backend.models.base import ContractModel

NonEmptyString = Annotated[str, Field(min_length=1)]


class ApprovalDecisionRequest(ContractModel):
    """Intentionally empty body.

    Approver identity and authority are derived only from the authenticated
    server-side token mapping. Unknown JSON fields therefore fail validation.
    """


class ApprovalResponse(ApprovalRecord):
    """Public representation of an approval record."""


class ApproverIdentity(ContractModel):
    """Trusted identity stored in ``app.state.approver_tokens``."""

    actor_id: NonEmptyString
    approval_level: ApprovalLevel
