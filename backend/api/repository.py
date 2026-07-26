"""Ticket persistence abstraction and in-memory implementation."""

from __future__ import annotations

import threading
from typing import Protocol
from uuid import UUID

from backend.models.domain import Ticket


class TicketRepository(Protocol):
    """Protocol defining ticket storage operations."""

    def create(self, ticket: Ticket) -> Ticket: ...

    def get(self, ticket_id: UUID) -> Ticket | None: ...

    def list_all(self) -> list[Ticket]: ...

    def health(self) -> None: ...


class InMemoryTicketRepository:
    """Thread-safe in-memory ticket storage."""

    def __init__(self, initial_tickets: list[Ticket] | None = None) -> None:
        self._lock = threading.Lock()
        self._tickets: dict[UUID, Ticket] = {}
        if initial_tickets:
            for ticket in initial_tickets:
                stored = ticket.model_copy(deep=True)
                self._tickets[stored.id] = stored

    def create(self, ticket: Ticket) -> Ticket:
        with self._lock:
            stored = ticket.model_copy(deep=True)
            self._tickets[stored.id] = stored
            return stored.model_copy(deep=True)

    def get(self, ticket_id: UUID) -> Ticket | None:
        with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None:
                return None
            return ticket.model_copy(deep=True)

    def list_all(self) -> list[Ticket]:
        with self._lock:
            return [t.model_copy(deep=True) for t in self._tickets.values()]

    def health(self) -> None:
        """The in-memory repository is ready once constructed."""
