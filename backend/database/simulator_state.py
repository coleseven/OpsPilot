"""Transactional durable storage and read facade for the deterministic simulator."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TypeVar, cast
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from simulator import Simulator, SimulatorSnapshot

from .models import AssetRecord, SimulatorStateRecord, TicketRecord
from .session import SessionFactory, session_scope

DEFAULT_SIMULATOR_STATE_ID = "default"
_Result = TypeVar("_Result")


class SimulatorStateConflictError(RuntimeError):
    """Raised when durable simulator state is missing, corrupt, or concurrently changed."""


class SQLAlchemySimulatorStateRepository:
    """Store one validated simulator snapshot in the caller's transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def ensure(self, simulator: Simulator) -> SimulatorStateRecord:
        """Seed the singleton once without replacing existing durable state."""

        existing = self.session.get(SimulatorStateRecord, DEFAULT_SIMULATOR_STATE_ID)
        if existing is not None:
            _validate_record(existing)
            return existing
        snapshot = simulator.export_snapshot()
        record = SimulatorStateRecord(
            id=DEFAULT_SIMULATOR_STATE_ID,
            schema_version=1,
            runtime_epoch=uuid4(),
            state_revision=snapshot.state_revision,
            snapshot=snapshot.model_dump(mode="json"),
            updated_at=datetime.now(UTC),
        )
        try:
            with self.session.begin_nested():
                self.session.add(record)
                self.session.flush()
        except IntegrityError as exc:
            winner = self.session.get(SimulatorStateRecord, DEFAULT_SIMULATOR_STATE_ID)
            if winner is None:
                raise SimulatorStateConflictError(
                    "durable simulator initialization lost an unresolved uniqueness race"
                ) from exc
            _validate_record(winner)
            return winner
        return record

    def get(self, *, for_update: bool = False) -> SimulatorStateRecord:
        statement = select(SimulatorStateRecord).where(
            SimulatorStateRecord.id == DEFAULT_SIMULATOR_STATE_ID
        )
        if for_update:
            statement = statement.with_for_update()
        record = self.session.scalar(statement.execution_options(populate_existing=True))
        if record is None:
            raise SimulatorStateConflictError("durable simulator state has not been initialized")
        _validate_record(record)
        return record

    def load(self, *, for_update: bool = False) -> tuple[SimulatorStateRecord, Simulator]:
        record = self.get(for_update=for_update)
        simulator = Simulator()
        simulator.restore_snapshot(record.snapshot)
        return record, simulator

    def save_cas(
        self,
        record: SimulatorStateRecord,
        simulator: Simulator,
        *,
        expected_revision: int,
        updated_at: datetime,
    ) -> SimulatorStateRecord:
        snapshot = simulator.export_snapshot()
        if snapshot.state_revision != expected_revision + 1:
            raise SimulatorStateConflictError(
                "a simulator mutation must advance the state revision exactly once"
            )
        result = cast(
            CursorResult[Any],
            self.session.execute(
                update(SimulatorStateRecord)
                .where(
                    SimulatorStateRecord.id == record.id,
                    SimulatorStateRecord.runtime_epoch == record.runtime_epoch,
                    SimulatorStateRecord.state_revision == expected_revision,
                )
                .values(
                    state_revision=snapshot.state_revision,
                    snapshot=snapshot.model_dump(mode="json"),
                    updated_at=updated_at,
                )
            ),
        )
        if result.rowcount != 1:
            raise SimulatorStateConflictError("durable simulator state changed concurrently")
        self.session.flush()
        return self.get()


class SQLAlchemySimulatorService:
    """Process-independent simulator facade used by API controls and read views.

    State-changing tool methods are deliberately absent. Approved remediation is
    available only through the durable workflow transaction coordinator.
    """

    def __init__(self, session_factory: SessionFactory) -> None:
        self.session_factory = session_factory

    def ensure_initialized(self, simulator: Simulator | None = None) -> None:
        with session_scope(self.session_factory) as session:
            seed = simulator or Simulator()
            SQLAlchemySimulatorStateRepository(session).ensure(seed)
            _bootstrap_catalog(session, seed)

    def health(self) -> None:
        """Validate that the durable snapshot remains present and restorable."""

        with session_scope(self.session_factory) as session:
            SQLAlchemySimulatorStateRepository(session).load()

    @property
    def state_revision(self) -> int:
        return self._read(lambda simulator: simulator.state_revision)

    @property
    def active_fault(self) -> str | None:
        return self._read(lambda simulator: simulator.active_fault)

    @property
    def assets(self) -> dict[UUID, Any]:
        return self._read(lambda simulator: simulator.assets)

    @property
    def tickets(self) -> dict[UUID, dict[str, Any]]:
        return self._read(lambda simulator: simulator.tickets)

    @property
    def events(self) -> dict[UUID, list[dict[str, Any]]]:
        return self._read(lambda simulator: simulator.events)

    @property
    def dns_records(self) -> dict[str, str]:
        return self._read(lambda simulator: simulator.dns_records)

    def reset(self) -> None:
        self._control(lambda simulator: simulator.reset())

    def inject_fault(self, scenario: str) -> None:
        self._control(lambda simulator: simulator.inject_fault(scenario))

    def get_asset(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.get_asset(**payload))

    def get_ticket(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.get_ticket(**payload))

    def resolve_hostname(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.resolve_hostname(**payload))

    def check_service_status(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.check_service_status(**payload))

    def query_system_metrics(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.query_system_metrics(**payload))

    def check_disk_usage(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.check_disk_usage(**payload))

    def check_port(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.check_port(**payload))

    def search_runbooks(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.search_runbooks(**payload))

    def get_recent_events(self, **payload: Any) -> dict[str, Any]:
        return self._read(lambda simulator: simulator.get_recent_events(**payload))

    def _read(self, operation: Callable[[Simulator], _Result]) -> _Result:
        with session_scope(self.session_factory) as session:
            _, simulator = SQLAlchemySimulatorStateRepository(session).load()
            return operation(simulator)

    def _control(self, operation: Callable[[Simulator], None]) -> None:
        with session_scope(self.session_factory) as session:
            repository = SQLAlchemySimulatorStateRepository(session)
            record, simulator = repository.load(for_update=True)
            before = simulator.state_revision
            operation(simulator)
            repository.save_cas(
                record,
                simulator,
                expected_revision=before,
                updated_at=datetime.now(UTC),
            )


def _validate_record(record: SimulatorStateRecord) -> SimulatorSnapshot:
    try:
        snapshot = SimulatorSnapshot.model_validate(record.snapshot)
    except Exception as exc:
        raise SimulatorStateConflictError("durable simulator snapshot is corrupt") from exc
    if record.schema_version != 1 or snapshot.schema_version != record.schema_version:
        raise SimulatorStateConflictError("durable simulator schema version is unsupported")
    if record.state_revision != snapshot.state_revision:
        raise SimulatorStateConflictError("simulator row revision does not match its snapshot")
    return snapshot


def _bootstrap_catalog(session: Session, simulator: Simulator) -> None:
    """Insert only missing fixed demo assets and tickets; never update existing rows."""

    existing_asset_ids = set(session.scalars(select(AssetRecord.id)))
    existing_hostnames = set(session.scalars(select(AssetRecord.hostname)))
    for asset in simulator.assets.values():
        if asset.id in existing_asset_ids or asset.hostname in existing_hostnames:
            continue
        try:
            with session.begin_nested():
                session.add(
                    AssetRecord(
                        id=asset.id,
                        hostname=asset.hostname,
                        asset_type=asset.asset_type,
                        ip_address=asset.ip_address,
                        operating_system=asset.operating_system,
                        owner=asset.owner,
                        services=list(asset.services),
                    )
                )
                session.flush()
        except IntegrityError:
            # Another initializer or a user-owned row won the insert race.
            # Never update either row.
            pass
        existing_asset_ids.add(asset.id)
        existing_hostnames.add(asset.hostname)

    existing_ticket_ids = set(session.scalars(select(TicketRecord.id)))
    for ticket_id, ticket in simulator.tickets.items():
        if ticket_id in existing_ticket_ids:
            continue
        try:
            with session.begin_nested():
                session.add(
                    TicketRecord(
                        id=ticket_id,
                        title=str(ticket["title"]),
                        description=str(ticket["description"]),
                        requester=str(ticket["requester"]),
                        affected_asset_id=cast(UUID | None, ticket["affected_asset_id"]),
                        status=str(ticket["status"]),
                        severity=(
                            str(ticket["severity"]) if ticket.get("severity") is not None else None
                        ),
                        category=(
                            str(ticket["category"]) if ticket.get("category") is not None else None
                        ),
                        created_at=cast(datetime, ticket["created_at"]),
                    )
                )
                session.flush()
        except IntegrityError:
            # Preserve the row that already owns the fixed identifier.
            pass
        existing_ticket_ids.add(ticket_id)
    session.flush()
