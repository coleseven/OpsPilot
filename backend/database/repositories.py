"""Small explicit repositories for ticket and append-only audit persistence."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models.domain import Asset, Ticket

from .models import AssetRecord, AuditEventRecord, TicketRecord
from .session import SessionFactory, session_scope


class DuplicateTicketError(ValueError):
    """Raised when a ticket identifier is already durable."""


class DuplicateAssetError(ValueError):
    """Raised when an asset identifier or hostname is already durable."""


def _ticket_record(ticket: Ticket) -> TicketRecord:
    return TicketRecord(
        id=ticket.id,
        title=ticket.title,
        description=ticket.description,
        requester=ticket.requester,
        affected_asset_id=ticket.affected_asset_id,
        status=ticket.status.value,
        severity=ticket.severity.value if ticket.severity else None,
        category=ticket.category.value if ticket.category else None,
        created_at=ticket.created_at,
    )


def _ticket_domain(record: TicketRecord) -> Ticket:
    return Ticket.model_validate(
        {
            "id": record.id,
            "title": record.title,
            "description": record.description,
            "requester": record.requester,
            "affected_asset_id": record.affected_asset_id,
            "status": record.status,
            "severity": record.severity,
            "category": record.category,
            "created_at": record.created_at,
        }
    )


class SQLAlchemyTicketRepository:
    """Ticket repository that participates in its caller's transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, ticket: Ticket) -> Ticket:
        if self.session.get(TicketRecord, ticket.id) is not None:
            raise DuplicateTicketError(f"ticket already exists: {ticket.id}")
        record = _ticket_record(ticket)
        self.session.add(record)
        try:
            self.session.flush()
        except IntegrityError as exc:
            # A failed flush poisons the SQLAlchemy transaction. Roll back
            # immediately so callers that handle this typed error cannot reuse
            # an invalid session.
            self.session.rollback()
            raise DuplicateTicketError(f"ticket already exists: {ticket.id}") from exc
        return _ticket_domain(record)

    def get(self, ticket_id: UUID) -> Ticket | None:
        record = self.session.get(TicketRecord, ticket_id)
        return _ticket_domain(record) if record else None

    def list_all(self) -> list[Ticket]:
        statement = select(TicketRecord).order_by(TicketRecord.created_at, TicketRecord.id)
        return [_ticket_domain(record) for record in self.session.scalars(statement)]


class SQLAlchemyTicketService:
    """Transaction-scoped ticket repository for long-lived API injection."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self.session_factory = session_factory

    def create(self, ticket: Ticket) -> Ticket:
        with session_scope(self.session_factory) as session:
            return SQLAlchemyTicketRepository(session).create(ticket)

    def get(self, ticket_id: UUID) -> Ticket | None:
        with session_scope(self.session_factory) as session:
            return SQLAlchemyTicketRepository(session).get(ticket_id)

    def list_all(self) -> list[Ticket]:
        with session_scope(self.session_factory) as session:
            return SQLAlchemyTicketRepository(session).list_all()

    def health(self) -> None:
        with session_scope(self.session_factory) as session:
            session.execute(text("SELECT 1"))


def _asset_record(asset: Asset) -> AssetRecord:
    return AssetRecord(
        id=asset.id,
        hostname=asset.hostname,
        asset_type=asset.asset_type.value,
        ip_address=str(asset.ip_address),
        operating_system=asset.operating_system,
        owner=asset.owner,
        services=list(asset.services),
    )


def _asset_domain(record: AssetRecord) -> Asset:
    return Asset.model_validate(
        {
            "id": record.id,
            "hostname": record.hostname,
            "asset_type": record.asset_type,
            "ip_address": record.ip_address,
            "operating_system": record.operating_system,
            "owner": record.owner,
            "services": list(record.services),
        }
    )


class SQLAlchemyAssetRepository:
    """Durable asset inventory with deterministic hostname ordering."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, asset: Asset) -> Asset:
        duplicate = self.session.scalar(
            select(AssetRecord.id).where(
                (AssetRecord.id == asset.id) | (AssetRecord.hostname == asset.hostname)
            )
        )
        if duplicate is not None:
            raise DuplicateAssetError(
                f"asset identifier or hostname already exists: {asset.hostname}"
            )
        record = _asset_record(asset)
        self.session.add(record)
        try:
            self.session.flush()
        except IntegrityError as exc:
            self.session.rollback()
            raise DuplicateAssetError(
                f"asset identifier or hostname already exists: {asset.hostname}"
            ) from exc
        return _asset_domain(record)

    def get(self, asset_id: UUID) -> Asset | None:
        record = self.session.get(AssetRecord, asset_id)
        return _asset_domain(record) if record else None

    def list_all(self) -> list[Asset]:
        statement = select(AssetRecord).order_by(AssetRecord.hostname, AssetRecord.id)
        return [_asset_domain(record) for record in self.session.scalars(statement)]


class SQLAlchemyAuditRepository:
    """Append and read immutable audit events in durable insertion order."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def append(self, event: AuditEventRecord) -> AuditEventRecord:
        if event.sequence is not None:
            raise ValueError("audit sequence is database assigned")
        self.session.add(event)
        self.session.flush()
        return event

    def list_for_ticket(self, ticket_id: UUID) -> list[AuditEventRecord]:
        statement = (
            select(AuditEventRecord)
            .where(AuditEventRecord.ticket_id == ticket_id)
            .order_by(AuditEventRecord.sequence)
        )
        return list(self.session.scalars(statement))
