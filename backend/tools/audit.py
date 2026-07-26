"""Audit sinks for tool-call records."""

from __future__ import annotations

from collections.abc import Sequence
from threading import RLock
from typing import Protocol

from backend.models import ToolCallRecord


class AuditSink(Protocol):
    def append(self, record: ToolCallRecord) -> None: ...


class InMemoryAuditSink:
    """Thread-safe development sink; records are returned as defensive copies."""

    def __init__(self) -> None:
        self._records: list[ToolCallRecord] = []
        self._lock = RLock()

    def append(self, record: ToolCallRecord) -> None:
        with self._lock:
            self._records.append(record.model_copy(deep=True))

    def records(self) -> Sequence[ToolCallRecord]:
        with self._lock:
            return tuple(record.model_copy(deep=True) for record in self._records)
