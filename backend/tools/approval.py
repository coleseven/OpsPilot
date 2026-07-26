"""Payload-bound, single-use human approval for state-changing tools."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel

from backend.models import (
    ApprovalLevel,
    ApprovalRecord,
    ApprovalStatus,
)

from .exceptions import (
    ApprovalNotFoundError,
    InvalidApprovalError,
)
from .registry import ToolSpec

_APPROVAL_RANK = {
    ApprovalLevel.NONE: 0,
    ApprovalLevel.OPERATOR: 1,
    ApprovalLevel.ADMIN: 2,
}


class ApprovalStore(Protocol):
    """Storage contract for approval records.

    Durable implementations should lock rows when ``for_update`` is true so
    approval decisions and consumption remain atomic across processes.
    """

    def save(self, record: ApprovalRecord) -> None: ...

    def get(
        self,
        approval_id: UUID,
        *,
        for_update: bool = False,
    ) -> ApprovalRecord | None: ...


class InMemoryApprovalStore:
    """Defensive-copy store used by deterministic tests and local demos."""

    def __init__(self) -> None:
        self._records: dict[UUID, ApprovalRecord] = {}

    def save(self, record: ApprovalRecord) -> None:
        self._records[record.id] = record.model_copy(deep=True)

    def get(
        self,
        approval_id: UUID,
        *,
        for_update: bool = False,
    ) -> ApprovalRecord | None:
        del for_update
        record = self._records.get(approval_id)
        return record.model_copy(deep=True) if record else None


def payload_digest(payload: BaseModel | dict[str, Any]) -> str:
    """Hash canonical JSON so approval cannot be replayed for changed arguments."""

    normalized = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
    canonical = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApprovalGate:
    """Thread-safe in-memory approval authority.

    The default store is process-local. A durable store can be injected without
    changing the gateway contract. Returned records are defensive copies to
    prevent mutation-based approval bypasses.
    """

    def __init__(
        self,
        *,
        default_ttl: timedelta = timedelta(minutes=30),
        store: ApprovalStore | None = None,
    ) -> None:
        if default_ttl <= timedelta(0):
            raise ValueError("default_ttl must be positive")
        self._default_ttl = default_ttl
        self._store = store or InMemoryApprovalStore()
        self._lock = RLock()

    def request(
        self,
        *,
        ticket_id: UUID,
        spec: ToolSpec,
        payload: BaseModel,
        state_revision: int | None,
        requested_by: str,
        reason: str,
        now: datetime | None = None,
    ) -> ApprovalRecord:
        if not spec.state_changing:
            raise InvalidApprovalError("read-only tools do not accept approvals")
        current = now or datetime.now(UTC)
        record = ApprovalRecord(
            ticket_id=ticket_id,
            tool_name=spec.name,
            payload_digest=payload_digest(payload),
            risk_level=spec.risk_level,
            required_level=spec.required_approval,
            state_revision=state_revision,
            requested_by=requested_by,
            reason=reason,
            expires_at=current + self._default_ttl,
            requested_at=current,
        )
        with self._lock:
            self._store.save(record)
        return record.model_copy(deep=True)

    def approve(
        self,
        approval_id: UUID,
        *,
        approved_by: str,
        approver_level: ApprovalLevel,
        now: datetime | None = None,
    ) -> ApprovalRecord:
        current = now or datetime.now(UTC)
        with self._lock:
            record = self._get_internal(approval_id, for_update=True)
            self._ensure_pending_and_current(record, current)
            if approved_by == record.requested_by:
                raise InvalidApprovalError("requester cannot approve their own action")
            if _APPROVAL_RANK[approver_level] < _APPROVAL_RANK[record.required_level]:
                raise InvalidApprovalError(
                    f"{approver_level.value} approval is below required "
                    f"{record.required_level.value} level"
                )
            record.status = ApprovalStatus.APPROVED
            record.approved_by = approved_by
            record.approver_level = approver_level
            record.decided_at = current
            self._store.save(record)
            return record.model_copy(deep=True)

    def reject(
        self,
        approval_id: UUID,
        *,
        rejected_by: str,
        now: datetime | None = None,
    ) -> ApprovalRecord:
        current = now or datetime.now(UTC)
        with self._lock:
            record = self._get_internal(approval_id, for_update=True)
            self._ensure_pending_and_current(record, current)
            record.status = ApprovalStatus.REJECTED
            record.approved_by = rejected_by
            record.decided_at = current
            self._store.save(record)
            return record.model_copy(deep=True)

    def consume(
        self,
        approval_id: UUID,
        *,
        ticket_id: UUID,
        spec: ToolSpec,
        payload: BaseModel,
        current_state_revision: int | None,
        now: datetime | None = None,
    ) -> ApprovalRecord:
        """Validate scope and atomically consume approval before execution."""

        current = now or datetime.now(UTC)
        with self._lock:
            record = self._get_internal(approval_id, for_update=True)
            if record.expires_at <= current:
                if record.status in {ApprovalStatus.PENDING, ApprovalStatus.APPROVED}:
                    record.status = ApprovalStatus.EXPIRED
                    self._store.save(record)
                raise InvalidApprovalError("approval has expired")
            if record.status is not ApprovalStatus.APPROVED:
                raise InvalidApprovalError(f"approval is {record.status.value}, not approved")
            if record.ticket_id != ticket_id:
                raise InvalidApprovalError("approval belongs to another ticket")
            if record.tool_name != spec.name:
                raise InvalidApprovalError("approval belongs to another tool")
            if record.payload_digest != payload_digest(payload):
                raise InvalidApprovalError("approved payload does not match tool input")
            if record.required_level is not spec.required_approval:
                raise InvalidApprovalError("tool approval policy changed after approval")
            if record.risk_level is not spec.risk_level:
                raise InvalidApprovalError("tool risk policy changed after approval")
            if record.state_revision != current_state_revision:
                record.status = ApprovalStatus.REJECTED
                self._store.save(record)
                raise InvalidApprovalError(
                    "backend state changed after approval was requested",
                    details={
                        "approved_state_revision": record.state_revision,
                        "current_state_revision": current_state_revision,
                    },
                )
            record.status = ApprovalStatus.CONSUMED
            record.consumed_at = current
            self._store.save(record)
            return record.model_copy(deep=True)

    def get(self, approval_id: UUID) -> ApprovalRecord:
        with self._lock:
            return self._get_internal(approval_id).model_copy(deep=True)

    def _get_internal(
        self,
        approval_id: UUID,
        *,
        for_update: bool = False,
    ) -> ApprovalRecord:
        record = self._store.get(approval_id, for_update=for_update)
        if record is None:
            raise ApprovalNotFoundError(approval_id)
        return record

    def _ensure_pending_and_current(
        self,
        record: ApprovalRecord,
        current: datetime,
    ) -> None:
        if record.expires_at <= current:
            record.status = ApprovalStatus.EXPIRED
            self._store.save(record)
            raise InvalidApprovalError("approval has expired")
        if record.status is not ApprovalStatus.PENDING:
            raise InvalidApprovalError(f"approval is {record.status.value}, not pending")
