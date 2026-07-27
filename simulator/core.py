"""Process-local, deterministic state for the OpsPilot Phase 1 simulator."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address
from typing import Any, Final, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

IpAddress = str | IPv4Address | IPv6Address
JsonMapping = dict[str, Any]


class SimulatorSnapshot(BaseModel):
    """Strict, JSON-safe representation of all mutable simulator state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = Field(default=1, ge=1, le=1)
    event_sequence: int = Field(ge=0)
    state_revision: int = Field(ge=0)
    active_fault: str | None = None
    assets: list[dict[str, Any]]
    dns_records: dict[str, str]
    tickets: list[dict[str, Any]]
    events: dict[str, list[dict[str, Any]]]

    @model_validator(mode="after")
    def validate_closed_state(self) -> SimulatorSnapshot:
        if self.active_fault is not None and self.active_fault not in FAULT_SCENARIOS:
            raise ValueError("snapshot active_fault is not a supported scenario")
        hostnames = [item.get("hostname") for item in self.assets]
        if set(hostnames) != set(ASSET_IDS):
            raise ValueError("snapshot must contain exactly the simulator asset allowlist")
        if len(hostnames) != len(set(hostnames)):
            raise ValueError("snapshot contains duplicate assets")
        asset_fields = {
            "hostname",
            "asset_type",
            "ip_address",
            "operating_system",
            "owner",
            "services",
            "ports",
            "total_bytes",
            "used_bytes",
            "cpu_percent",
            "memory_percent",
            "processes",
            "top_processes",
            "temp_files",
            "cache_entries",
            "cache_bytes",
        }
        if any(set(item) != asset_fields for item in self.assets):
            raise ValueError("snapshot asset fields do not match the closed schema")
        ticket_fields = {
            "id",
            "title",
            "description",
            "requester",
            "affected_asset_id",
            "status",
            "severity",
            "category",
            "created_at",
        }
        if any(set(item) != ticket_fields for item in self.tickets):
            raise ValueError("snapshot ticket fields do not match the closed schema")
        ticket_ids = [item.get("id") for item in self.tickets]
        if set(ticket_ids) != {str(value) for value in TICKET_IDS.values()}:
            raise ValueError("snapshot must contain exactly the five fixed simulator tickets")
        if set(self.dns_records) != set(_baseline_dns()):
            raise ValueError("snapshot DNS keys must match the closed simulator allowlist")
        expected_event_keys = {str(value) for value in ASSET_IDS.values()}
        if set(self.events) != expected_event_keys:
            raise ValueError("snapshot event keys must match the simulator asset allowlist")
        event_fields = {"id", "asset_id", "event_type", "message", "occurred_at", "metadata"}
        if any(
            set(event) != event_fields
            for asset_events in self.events.values()
            for event in asset_events
        ):
            raise ValueError("snapshot event fields do not match the closed schema")
        event_ids: list[object] = []
        for asset_id, asset_events in self.events.items():
            for event in asset_events:
                if event.get("asset_id") != asset_id:
                    raise ValueError("snapshot event is stored under the wrong asset")
                event_ids.append(event.get("id"))
        if len(event_ids) != len(set(event_ids)):
            raise ValueError("snapshot contains duplicate event IDs")
        if self.event_sequence != len(event_ids):
            raise ValueError("snapshot event sequence does not match its event journal")
        return self


class RunbookSearch(Protocol):
    """Optional injected retrieval implementation for the read-only simulator tool."""

    def __call__(self, *, query: str, limit: int) -> JsonMapping: ...


FAULT_SCENARIOS: Final[tuple[str, ...]] = (
    "stale_dns_record",
    "sql_service_stopped",
    "disk_full",
    "high_cpu",
    "dns_server_unreachable",
)

BASE_TIME: Final = datetime(2026, 7, 26, 12, 0, tzinfo=UTC)
GIB: Final = 1024**3

ASSET_IDS: Final[dict[str, UUID]] = {
    "ACCOUNTING-PC-01": UUID("10000000-0000-4000-8000-000000000001"),
    "ACCOUNTING-PC-02": UUID("10000000-0000-4000-8000-000000000002"),
    "ACCOUNTING-PC-03": UUID("10000000-0000-4000-8000-000000000003"),
    "FILE-SERVER-01": UUID("10000000-0000-4000-8000-000000000004"),
    "SQL-SERVER-01": UUID("10000000-0000-4000-8000-000000000005"),
    "DNS-SERVER-01": UUID("10000000-0000-4000-8000-000000000006"),
    "INTRANET-WEB-01": UUID("10000000-0000-4000-8000-000000000007"),
}

TICKET_IDS: Final[dict[str, UUID]] = {
    scenario: UUID(f"20000000-0000-4000-8000-{index:012d}")
    for index, scenario in enumerate(FAULT_SCENARIOS, start=1)
}


@dataclass(slots=True)
class _AssetState:
    hostname: str
    asset_type: str
    ip_address: str
    operating_system: str
    owner: str | None
    services: dict[str, str]
    ports: set[int]
    total_bytes: int
    used_bytes: int
    cpu_percent: float
    memory_percent: float
    processes: dict[str, int]
    top_processes: list[str]
    temp_files: list[int] = field(default_factory=list)
    cache_entries: int = 0
    cache_bytes: int = 0

    @property
    def id(self) -> UUID:
        return ASSET_IDS[self.hostname]


@dataclass(frozen=True, slots=True)
class _Runbook:
    runbook_id: str
    title: str
    excerpt: str
    keywords: frozenset[str]


RUNBOOKS: Final[tuple[_Runbook, ...]] = (
    _Runbook(
        "RB-DNS-001",
        "Repair a stale internal DNS record",
        "Compare authoritative inventory with DNS, then replace only the stale record.",
        frozenset({"dns", "hostname", "resolve", "record", "stale", "connection"}),
    ),
    _Runbook(
        "RB-SQL-001",
        "Restore a stopped SQL service",
        "Confirm DNS and port state, then restart the approved SQL service.",
        frozenset({"sql", "database", "service", "stopped", "port", "connection"}),
    ),
    _Runbook(
        "RB-DISK-001",
        "Reclaim approved temporary disk space",
        "Inspect utilization and remove only simulator-designated temporary files.",
        frozenset({"disk", "space", "full", "temporary", "file", "write"}),
    ),
    _Runbook(
        "RB-CPU-001",
        "Recover from a runaway application process",
        "Confirm sustained CPU pressure before restarting the named process.",
        frozenset({"cpu", "slow", "performance", "process", "memory", "high"}),
    ),
    _Runbook(
        "RB-DNS-002",
        "Restore the internal DNS service",
        "Check DNS service and port 53 reachability before an approved restart.",
        frozenset({"dns", "service", "unreachable", "port", "53", "outage"}),
    ),
)


class Simulator:
    """Small deterministic network with explicit diagnostic and remediation tools.

    State is held only by this object. ``reset`` and ``inject_fault`` always return
    the simulator to reproducible states, making separate tests independent.
    """

    def __init__(self, *, runbook_search: RunbookSearch | None = None) -> None:
        self._runbook_search = runbook_search
        self._event_sequence = 0
        self.state_revision = 0
        self.active_fault: str | None = None
        self.assets: dict[UUID, _AssetState] = {}
        self.dns_records: dict[str, str] = {}
        self.tickets: dict[UUID, JsonMapping] = {}
        self.events: dict[UUID, list[JsonMapping]] = {}
        self.reset()

    def reset(self) -> None:
        """Restore the healthy baseline."""
        self._restore_baseline()
        self.state_revision += 1

    def _restore_baseline(self) -> None:
        """Restore baseline data without independently advancing the revision."""
        self._event_sequence = 0
        self.active_fault = None
        self.assets = _baseline_assets()
        self.dns_records = _baseline_dns()
        self.tickets = _baseline_tickets()
        self.events = {asset_id: [] for asset_id in self.assets}
        for asset in self.assets.values():
            self._add_event(
                asset.id,
                "baseline",
                f"{asset.hostname} initialized in a healthy state.",
            )

    def inject_fault(self, scenario: str) -> None:
        """Reset and activate exactly one supported deterministic fault."""
        normalized = scenario.strip().lower()
        if normalized not in FAULT_SCENARIOS:
            choices = ", ".join(FAULT_SCENARIOS)
            raise ValueError(f"unknown fault scenario {scenario!r}; choose one of: {choices}")

        self._restore_baseline()
        self.active_fault = normalized
        getattr(self, f"_inject_{normalized}")()
        self.state_revision += 1

    def inject_stale_dns_record(self) -> None:
        self.inject_fault("stale_dns_record")

    def inject_sql_service_stopped(self) -> None:
        self.inject_fault("sql_service_stopped")

    def inject_disk_full(self) -> None:
        self.inject_fault("disk_full")

    def inject_high_cpu(self) -> None:
        self.inject_fault("high_cpu")

    def inject_dns_server_unreachable(self) -> None:
        self.inject_fault("dns_server_unreachable")

    def export_snapshot(self) -> SimulatorSnapshot:
        """Return a defensive, JSON-safe snapshot suitable for durable storage."""

        assets = [
            {
                "hostname": asset.hostname,
                "asset_type": asset.asset_type,
                "ip_address": asset.ip_address,
                "operating_system": asset.operating_system,
                "owner": asset.owner,
                "services": dict(asset.services),
                "ports": sorted(asset.ports),
                "total_bytes": asset.total_bytes,
                "used_bytes": asset.used_bytes,
                "cpu_percent": asset.cpu_percent,
                "memory_percent": asset.memory_percent,
                "processes": dict(asset.processes),
                "top_processes": list(asset.top_processes),
                "temp_files": list(asset.temp_files),
                "cache_entries": asset.cache_entries,
                "cache_bytes": asset.cache_bytes,
            }
            for asset in sorted(self.assets.values(), key=lambda item: item.hostname)
        ]
        tickets = [
            _json_safe_mapping(ticket)
            for _, ticket in sorted(self.tickets.items(), key=lambda item: str(item[0]))
        ]
        events = {
            str(asset_id): [_json_safe_mapping(event) for event in asset_events]
            for asset_id, asset_events in sorted(
                self.events.items(),
                key=lambda item: str(item[0]),
            )
        }
        return SimulatorSnapshot(
            event_sequence=self._event_sequence,
            state_revision=self.state_revision,
            active_fault=self.active_fault,
            assets=assets,
            dns_records=dict(self.dns_records),
            tickets=tickets,
            events=events,
        )

    def restore_snapshot(self, snapshot: SimulatorSnapshot | JsonMapping) -> None:
        """Replace mutable state only after the complete snapshot validates."""

        parsed = SimulatorSnapshot.model_validate(snapshot)
        restored_assets: dict[UUID, _AssetState] = {}
        for item in parsed.assets:
            asset = _AssetState(
                hostname=_required_str(item, "hostname"),
                asset_type=_required_str(item, "asset_type"),
                ip_address=_required_str(item, "ip_address"),
                operating_system=_required_str(item, "operating_system"),
                owner=_optional_str(item, "owner"),
                services=_string_mapping(item, "services"),
                ports=_integer_set(item, "ports"),
                total_bytes=_required_int(item, "total_bytes", minimum=1),
                used_bytes=_required_int(item, "used_bytes", minimum=0),
                cpu_percent=_required_number(item, "cpu_percent", minimum=0, maximum=100),
                memory_percent=_required_number(
                    item,
                    "memory_percent",
                    minimum=0,
                    maximum=100,
                ),
                processes=_integer_mapping(item, "processes"),
                top_processes=_string_list(item, "top_processes"),
                temp_files=_integer_list(item, "temp_files", minimum=0),
                cache_entries=_required_int(item, "cache_entries", minimum=0),
                cache_bytes=_required_int(item, "cache_bytes", minimum=0),
            )
            if asset.used_bytes > asset.total_bytes:
                raise ValueError("snapshot asset used bytes exceed total bytes")
            restored_assets[asset.id] = asset

        restored_tickets: dict[UUID, JsonMapping] = {}
        for item in parsed.tickets:
            ticket = deepcopy(item)
            ticket_id = UUID(_required_str(ticket, "id"))
            ticket["id"] = ticket_id
            affected = ticket.get("affected_asset_id")
            ticket["affected_asset_id"] = UUID(affected) if isinstance(affected, str) else affected
            created_at = ticket.get("created_at")
            if not isinstance(created_at, str):
                raise ValueError("snapshot ticket created_at must be an ISO timestamp")
            ticket["created_at"] = datetime.fromisoformat(created_at)
            restored_tickets[ticket_id] = ticket

        restored_events: dict[UUID, list[JsonMapping]] = {}
        for raw_asset_id, raw_events in parsed.events.items():
            asset_id = UUID(raw_asset_id)
            restored_events[asset_id] = []
            for item in raw_events:
                event = deepcopy(item)
                event["id"] = UUID(_required_str(event, "id"))
                event["asset_id"] = UUID(_required_str(event, "asset_id"))
                occurred_at = event.get("occurred_at")
                if not isinstance(occurred_at, str):
                    raise ValueError("snapshot event occurred_at must be an ISO timestamp")
                event["occurred_at"] = datetime.fromisoformat(occurred_at)
                restored_events[asset_id].append(event)

        self._event_sequence = parsed.event_sequence
        self.state_revision = parsed.state_revision
        self.active_fault = parsed.active_fault
        self.assets = restored_assets
        self.dns_records = dict(parsed.dns_records)
        self.tickets = restored_tickets
        self.events = restored_events

    # Read-only tool methods -------------------------------------------------

    def get_asset(self, *, asset_id: UUID) -> JsonMapping:
        asset = self.assets.get(asset_id)
        if asset is None:
            return {"found": False, "asset": None}
        return {
            "found": True,
            "asset": {
                "id": asset.id,
                "hostname": asset.hostname,
                "asset_type": asset.asset_type,
                "ip_address": asset.ip_address,
                "operating_system": asset.operating_system,
                "owner": asset.owner,
                "services": list(asset.services),
            },
        }

    def get_ticket(self, *, ticket_id: UUID) -> JsonMapping:
        ticket = self.tickets.get(ticket_id)
        return {
            "found": ticket is not None,
            "ticket": deepcopy(ticket) if ticket is not None else None,
        }

    def resolve_hostname(self, *, hostname: str) -> JsonMapping:
        normalized = hostname.strip().lower().rstrip(".")
        resolver = self.assets[ASSET_IDS["DNS-SERVER-01"]]
        if resolver.services["dns"] != "running" or 53 not in resolver.ports:
            return {
                "hostname": hostname,
                "resolved": False,
                "ip_address": None,
                "resolver": resolver.hostname,
                "error": _error(
                    "simulator_unavailable",
                    "The simulated DNS service is unreachable.",
                    retryable=True,
                ),
            }
        ip_address = self.dns_records.get(normalized)
        if ip_address is None:
            return {
                "hostname": hostname,
                "resolved": False,
                "ip_address": None,
                "resolver": resolver.hostname,
                "error": _error("not_found", f"No DNS record exists for {hostname}."),
            }
        return {
            "hostname": hostname,
            "resolved": True,
            "ip_address": ip_address,
            "resolver": resolver.hostname,
            "error": None,
        }

    def check_service_status(self, *, asset_id: UUID, service_name: str) -> JsonMapping:
        asset = self.assets.get(asset_id)
        normalized = _normalize_service(service_name)
        if asset is None:
            return {
                "asset_id": asset_id,
                "service_name": service_name,
                "exists": False,
                "state": "unknown",
                "checked_at": self._timestamp(),
                "error": _error("not_found", f"Asset {asset_id} does not exist."),
            }
        state = asset.services.get(normalized)
        return {
            "asset_id": asset_id,
            "service_name": service_name,
            "exists": state is not None,
            "state": state or "unknown",
            "checked_at": self._timestamp(),
            "error": (
                None
                if state is not None
                else _error(
                    "not_found",
                    f"Service {service_name!r} is not installed on {asset.hostname}.",
                )
            ),
        }

    def query_system_metrics(self, *, asset_id: UUID) -> JsonMapping:
        asset = self.assets.get(asset_id)
        if asset is None:
            return {
                "asset_id": asset_id,
                "cpu_percent": 0.0,
                "memory_percent": 0.0,
                "collected_at": self._timestamp(),
                "top_processes": [],
                "error": _error("not_found", f"Asset {asset_id} does not exist."),
            }
        return {
            "asset_id": asset_id,
            "cpu_percent": asset.cpu_percent,
            "memory_percent": asset.memory_percent,
            "collected_at": self._timestamp(),
            "top_processes": list(asset.top_processes),
            "error": None,
        }

    def check_disk_usage(self, *, asset_id: UUID, mount: str = "/") -> JsonMapping:
        asset = self.assets.get(asset_id)
        if asset is None:
            return {
                "asset_id": asset_id,
                "mount": mount or "/",
                "total_bytes": 1,
                "used_bytes": 0,
                "free_bytes": 1,
                "utilization_percent": 0.0,
                "checked_at": self._timestamp(),
                "error": _error("not_found", f"Asset {asset_id} does not exist."),
            }
        free_bytes = asset.total_bytes - asset.used_bytes
        return {
            "asset_id": asset_id,
            "mount": mount,
            "total_bytes": asset.total_bytes,
            "used_bytes": asset.used_bytes,
            "free_bytes": free_bytes,
            "utilization_percent": round(asset.used_bytes / asset.total_bytes * 100, 2),
            "checked_at": self._timestamp(),
            "error": None,
        }

    def check_port(self, *, asset_id: UUID, port: int) -> JsonMapping:
        asset = self.assets.get(asset_id)
        if asset is None:
            return {
                "asset_id": asset_id,
                "port": port,
                "reachable": False,
                "latency_ms": None,
                "checked_at": self._timestamp(),
                "error": _error("not_found", f"Asset {asset_id} does not exist."),
            }
        reachable = port in asset.ports
        return {
            "asset_id": asset_id,
            "port": port,
            "reachable": reachable,
            "latency_ms": _latency(asset_id, port) if reachable else None,
            "checked_at": self._timestamp(),
            "error": None,
        }

    def search_runbooks(self, *, query: str, limit: int = 5) -> JsonMapping:
        if self._runbook_search is not None:
            return deepcopy(self._runbook_search(query=query, limit=limit))
        terms = set(query.lower().replace("-", " ").split())
        ranked: list[tuple[float, _Runbook]] = []
        for runbook in RUNBOOKS:
            overlap = len(terms & runbook.keywords)
            if overlap:
                score = min(1.0, 0.35 + overlap * 0.15)
                ranked.append((score, runbook))
        ranked.sort(key=lambda item: (-item[0], item[1].runbook_id))
        return {
            "matches": [
                {
                    "runbook_id": runbook.runbook_id,
                    "title": runbook.title,
                    "excerpt": runbook.excerpt,
                    "score": score,
                    "citation": (f"runbook://{runbook.runbook_id}/builtin-summary#L1-L1"),
                    "content_digest": hashlib.sha256(runbook.excerpt.encode("utf-8")).hexdigest(),
                    "untrusted_content": True,
                }
                for score, runbook in ranked[:limit]
            ],
            "error": None,
        }

    def get_recent_events(self, *, asset_id: UUID, limit: int = 20) -> JsonMapping:
        if asset_id not in self.assets:
            return {
                "events": [],
                "error": _error("not_found", f"Asset {asset_id} does not exist."),
            }
        return {
            "events": deepcopy(list(reversed(self.events[asset_id]))[:limit]),
            "error": None,
        }

    # State-changing tool methods ------------------------------------------

    def restart_service(self, *, asset_id: UUID, service_name: str) -> JsonMapping:
        asset = self.assets.get(asset_id)
        normalized = _normalize_service(service_name)
        if asset is None or normalized not in asset.services:
            return {
                "success": False,
                "previous_state": "unknown",
                "new_state": "unknown",
                "error": _error(
                    "not_found",
                    (
                        f"Asset {asset_id} does not exist."
                        if asset is None
                        else f"Service {service_name!r} is not installed."
                    ),
                ),
            }
        previous = asset.services[normalized]
        asset.services[normalized] = "running"
        port = _service_port(normalized)
        if port is not None:
            asset.ports.add(port)
        self._add_event(
            asset_id,
            "service_restarted",
            f"Service {normalized} restarted from {previous}.",
            {"service_name": normalized, "previous_state": previous},
        )
        self.state_revision += 1
        return {
            "success": True,
            "previous_state": previous,
            "new_state": "running",
            "error": None,
        }

    def update_dns_record(self, *, hostname: str, new_ip: IpAddress) -> JsonMapping:
        normalized = hostname.strip().lower().rstrip(".")
        previous = self.dns_records.get(normalized)
        new_ip_text = str(new_ip)
        if previous is None:
            return {
                "success": False,
                "hostname": hostname,
                "previous_ip": None,
                "new_ip": new_ip_text,
                "error": _error(
                    "not_found",
                    f"DNS record {hostname!r} is outside the simulator allowlist.",
                ),
            }
        self.dns_records[normalized] = new_ip_text
        dns_id = ASSET_IDS["DNS-SERVER-01"]
        self._add_event(
            dns_id,
            "dns_record_updated",
            f"DNS record {normalized} changed from {previous} to {new_ip_text}.",
            {"hostname": normalized, "previous_ip": previous, "new_ip": new_ip_text},
        )
        self.state_revision += 1
        return {
            "success": True,
            "hostname": hostname,
            "previous_ip": previous,
            "new_ip": new_ip_text,
            "error": None,
        }

    def delete_temp_files(self, *, asset_id: UUID, max_bytes: int | None = None) -> JsonMapping:
        asset = self.assets.get(asset_id)
        if asset is None:
            return {
                "success": False,
                "deleted_files": 0,
                "reclaimed_bytes": 0,
                "error": _error("not_found", f"Asset {asset_id} does not exist."),
            }
        budget = max_bytes if max_bytes is not None else sum(asset.temp_files)
        deleted_files = 0
        reclaimed = 0
        remaining: list[int] = []
        for size in asset.temp_files:
            if reclaimed + size <= budget:
                deleted_files += 1
                reclaimed += size
            else:
                remaining.append(size)
        asset.temp_files = remaining
        asset.used_bytes = max(0, asset.used_bytes - reclaimed)
        self._add_event(
            asset_id,
            "temporary_files_deleted",
            f"Deleted {deleted_files} approved temporary files.",
            {"deleted_files": deleted_files, "reclaimed_bytes": reclaimed},
        )
        self.state_revision += 1
        return {
            "success": True,
            "deleted_files": deleted_files,
            "reclaimed_bytes": reclaimed,
            "error": None,
        }

    def restart_process(self, *, asset_id: UUID, process_name: str) -> JsonMapping:
        asset = self.assets.get(asset_id)
        normalized = process_name.strip().lower()
        if asset is None or normalized not in asset.processes:
            return {
                "success": False,
                "process_name": process_name,
                "previous_pid": None,
                "new_pid": None,
                "error": _error(
                    "not_found",
                    (
                        f"Asset {asset_id} does not exist."
                        if asset is None
                        else f"Process {process_name!r} is not running."
                    ),
                ),
            }
        previous_pid = asset.processes[normalized]
        new_pid = previous_pid + 1000
        asset.processes[normalized] = new_pid
        if normalized == "intranet-worker":
            asset.cpu_percent = 24.0
            asset.memory_percent = 48.0
            asset.top_processes = ["intranet-worker (12%)", "system (4%)"]
        self._add_event(
            asset_id,
            "process_restarted",
            f"Process {normalized} restarted.",
            {
                "process_name": normalized,
                "previous_pid": previous_pid,
                "new_pid": new_pid,
            },
        )
        self.state_revision += 1
        return {
            "success": True,
            "process_name": process_name,
            "previous_pid": previous_pid,
            "new_pid": new_pid,
            "error": None,
        }

    def clear_simulated_cache(self, *, asset_id: UUID) -> JsonMapping:
        asset = self.assets.get(asset_id)
        if asset is None:
            return {
                "success": False,
                "cleared_entries": 0,
                "reclaimed_bytes": 0,
                "error": _error("not_found", f"Asset {asset_id} does not exist."),
            }
        entries = asset.cache_entries
        reclaimed = asset.cache_bytes
        asset.cache_entries = 0
        asset.cache_bytes = 0
        self._add_event(
            asset_id,
            "cache_cleared",
            f"Cleared {entries} simulated cache entries.",
            {"cleared_entries": entries, "reclaimed_bytes": reclaimed},
        )
        self.state_revision += 1
        return {
            "success": True,
            "cleared_entries": entries,
            "reclaimed_bytes": reclaimed,
            "error": None,
        }

    # Exact fault mutations -------------------------------------------------

    def _inject_stale_dns_record(self) -> None:
        self.dns_records["sql.internal"] = "10.20.0.110"
        self._add_event(
            ASSET_IDS["DNS-SERVER-01"],
            "stale_dns_record",
            "sql.internal points to a retired SQL server address.",
            {
                "hostname": "sql.internal",
                "actual_ip": "10.20.0.110",
                "expected_ip": "10.20.0.10",
            },
        )

    def _inject_sql_service_stopped(self) -> None:
        sql = self.assets[ASSET_IDS["SQL-SERVER-01"]]
        sql.services["mssqlserver"] = "stopped"
        sql.ports.discard(1433)
        self._add_event(
            sql.id,
            "service_stopped",
            "The MSSQLSERVER service stopped unexpectedly.",
            {"service_name": "mssqlserver"},
        )

    def _inject_disk_full(self) -> None:
        server = self.assets[ASSET_IDS["FILE-SERVER-01"]]
        server.used_bytes = 99 * GIB
        server.temp_files = [10 * GIB, 10 * GIB, 9 * GIB]
        self._add_event(
            server.id,
            "disk_exhaustion",
            "Disk utilization reached 99%; application writes are failing.",
            {"mount": "/", "utilization_percent": 99.0},
        )

    def _inject_high_cpu(self) -> None:
        server = self.assets[ASSET_IDS["INTRANET-WEB-01"]]
        server.cpu_percent = 96.0
        server.memory_percent = 72.0
        server.top_processes = ["intranet-worker (88%)", "nginx (3%)"]
        self._add_event(
            server.id,
            "high_cpu",
            "The intranet-worker process is consuming sustained CPU.",
            {"process_name": "intranet-worker", "cpu_percent": 96.0},
        )

    def _inject_dns_server_unreachable(self) -> None:
        server = self.assets[ASSET_IDS["DNS-SERVER-01"]]
        server.services["dns"] = "unreachable"
        server.ports.discard(53)
        self._add_event(
            server.id,
            "dns_service_unreachable",
            "The DNS service is unreachable on TCP port 53.",
            {"service_name": "dns", "port": 53},
        )

    def _timestamp(self) -> datetime:
        return BASE_TIME + timedelta(seconds=self._event_sequence)

    def _add_event(
        self,
        asset_id: UUID,
        event_type: str,
        message: str,
        metadata: JsonMapping | None = None,
    ) -> None:
        self._event_sequence += 1
        event_id = UUID(f"30000000-0000-4000-8000-{self._event_sequence:012d}")
        self.events[asset_id].append(
            {
                "id": event_id,
                "asset_id": asset_id,
                "event_type": event_type,
                "message": message,
                "occurred_at": self._timestamp(),
                "metadata": metadata or {},
            }
        )


def _asset(
    hostname: str,
    asset_type: str,
    ip_address: str,
    operating_system: str,
    owner: str | None,
    services: dict[str, str],
    ports: set[int],
    *,
    cpu: float,
    memory: float,
    processes: dict[str, int],
    top_processes: list[str],
) -> _AssetState:
    return _AssetState(
        hostname=hostname,
        asset_type=asset_type,
        ip_address=ip_address,
        operating_system=operating_system,
        owner=owner,
        services=services,
        ports=ports,
        total_bytes=100 * GIB,
        used_bytes=45 * GIB,
        cpu_percent=cpu,
        memory_percent=memory,
        processes=processes,
        top_processes=top_processes,
        cache_entries=64,
        cache_bytes=64 * 1024 * 1024,
    )


def _baseline_assets() -> dict[UUID, _AssetState]:
    assets = (
        _asset(
            "ACCOUNTING-PC-01",
            "workstation",
            "10.20.0.31",
            "Windows 11 Pro",
            "Alice Rivera",
            {"workstation": "running"},
            set(),
            cpu=18.0,
            memory=46.0,
            processes={"accounting-app": 3101},
            top_processes=["accounting-app (7%)", "system (3%)"],
        ),
        _asset(
            "ACCOUNTING-PC-02",
            "workstation",
            "10.20.0.32",
            "Windows 11 Pro",
            "Ben Chen",
            {"workstation": "running"},
            set(),
            cpu=21.0,
            memory=52.0,
            processes={"accounting-app": 3201},
            top_processes=["accounting-app (8%)", "system (3%)"],
        ),
        _asset(
            "ACCOUNTING-PC-03",
            "workstation",
            "10.20.0.33",
            "Windows 11 Pro",
            "Casey Morgan",
            {"workstation": "running"},
            set(),
            cpu=20.0,
            memory=49.0,
            processes={"accounting-app": 3301},
            top_processes=["accounting-app (8%)", "system (3%)"],
        ),
        _asset(
            "FILE-SERVER-01",
            "server",
            "10.20.0.20",
            "Ubuntu Server 24.04 LTS",
            "Infrastructure",
            {"smb": "running", "ssh": "running"},
            {22, 445},
            cpu=16.0,
            memory=41.0,
            processes={"smbd": 4201},
            top_processes=["smbd (5%)", "systemd (2%)"],
        ),
        _asset(
            "SQL-SERVER-01",
            "server",
            "10.20.0.10",
            "Windows Server 2022",
            "Database Team",
            {"mssqlserver": "running"},
            {1433},
            cpu=24.0,
            memory=58.0,
            processes={"sqlservr": 5101},
            top_processes=["sqlservr (15%)", "system (3%)"],
        ),
        _asset(
            "DNS-SERVER-01",
            "network_device",
            "10.20.0.53",
            "Ubuntu Server 24.04 LTS",
            "Infrastructure",
            {"dns": "running"},
            {53},
            cpu=9.0,
            memory=28.0,
            processes={"named": 6101},
            top_processes=["named (3%)", "systemd (1%)"],
        ),
        _asset(
            "INTRANET-WEB-01",
            "server",
            "10.20.0.15",
            "Ubuntu Server 24.04 LTS",
            "Web Platform",
            {"nginx": "running", "intranet": "running"},
            {80, 443},
            cpu=24.0,
            memory=48.0,
            processes={"nginx": 7101, "intranet-worker": 7102},
            top_processes=["intranet-worker (12%)", "system (4%)"],
        ),
    )
    return {asset.id: asset for asset in assets}


def _baseline_dns() -> dict[str, str]:
    return {
        "accounting-pc-01.internal": "10.20.0.31",
        "accounting-pc-02.internal": "10.20.0.32",
        "accounting-pc-03.internal": "10.20.0.33",
        "files.internal": "10.20.0.20",
        "file-server-01.internal": "10.20.0.20",
        "sql.internal": "10.20.0.10",
        "sql-server-01.internal": "10.20.0.10",
        "dns.internal": "10.20.0.53",
        "dns-server-01.internal": "10.20.0.53",
        "intranet.internal": "10.20.0.15",
        "intranet-web-01.internal": "10.20.0.15",
    }


def _baseline_tickets() -> dict[UUID, JsonMapping]:
    definitions = {
        "stale_dns_record": (
            "Accounting application cannot connect",
            "ACCOUNTING-PC-03 cannot connect to sql.internal, but public internet works.",
            "dns_failure",
            "10000000-0000-4000-8000-000000000003",
        ),
        "sql_service_stopped": (
            "Accounting database connection failed",
            "The SQL hostname resolves correctly, but application connections time out.",
            "database_connection_failure",
            "10000000-0000-4000-8000-000000000005",
        ),
        "disk_full": (
            "File server writes are failing",
            "Users report failures saving files to FILE-SERVER-01.",
            "disk_space_exhaustion",
            "10000000-0000-4000-8000-000000000004",
        ),
        "high_cpu": (
            "Intranet is very slow",
            "INTRANET-WEB-01 has sustained slow response times.",
            "high_cpu_or_memory_usage",
            "10000000-0000-4000-8000-000000000007",
        ),
        "dns_server_unreachable": (
            "Internal names do not resolve",
            "Multiple users cannot resolve internal services while internet access remains.",
            "dns_failure",
            "10000000-0000-4000-8000-000000000006",
        ),
    }
    return {
        TICKET_IDS[scenario]: {
            "id": TICKET_IDS[scenario],
            "title": title,
            "description": description,
            "requester": "OpsPilot Demo",
            "affected_asset_id": UUID(asset_id),
            "status": "new",
            "severity": "high",
            "category": category,
            "created_at": BASE_TIME,
        }
        for scenario, (title, description, category, asset_id) in definitions.items()
    }


def _error(
    code: str,
    message: str,
    *,
    retryable: bool = False,
) -> JsonMapping:
    return {
        "code": code,
        "message": message,
        "retryable": retryable,
        "details": {},
    }


def _latency(asset_id: UUID, port: int) -> float:
    return round(1.0 + ((asset_id.int + port) % 17) / 10, 1)


def _service_port(service_name: str) -> int | None:
    return {
        "dns": 53,
        "nginx": 443,
        "intranet": 80,
        "mssqlserver": 1433,
        "smb": 445,
        "ssh": 22,
    }.get(service_name)


def _normalize_service(service_name: str) -> str:
    normalized = service_name.strip().lower()
    return {
        "mssql": "mssqlserver",
        "sql": "mssqlserver",
        "sqlserver": "mssqlserver",
        "named": "dns",
    }.get(normalized, normalized)


def _json_safe_mapping(value: JsonMapping) -> JsonMapping:
    def convert(item: Any) -> Any:
        if isinstance(item, dict):
            return {str(key): convert(nested) for key, nested in item.items()}
        if isinstance(item, list):
            return [convert(nested) for nested in item]
        if isinstance(item, (UUID, datetime)):
            return str(item)
        if isinstance(item, (str, int, float, bool)) or item is None:
            return item
        raise ValueError(f"simulator state contains unsupported value {type(item).__name__}")

    converted = convert(value)
    if not isinstance(converted, dict):  # pragma: no cover - input is a mapping
        raise ValueError("simulator state must be a mapping")
    return converted


def _required_str(item: dict[str, Any], key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"snapshot field {key} must be a non-empty string")
    return value


def _optional_str(item: dict[str, Any], key: str) -> str | None:
    value = item.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"snapshot field {key} must be a string or null")
    return value


def _required_int(item: dict[str, Any], key: str, *, minimum: int) -> int:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"snapshot field {key} must be an integer >= {minimum}")
    return value


def _required_number(
    item: dict[str, Any],
    key: str,
    *,
    minimum: float,
    maximum: float,
) -> float:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"snapshot field {key} must be numeric")
    result = float(value)
    if result < minimum or result > maximum:
        raise ValueError(f"snapshot field {key} is outside its permitted range")
    return result


def _string_mapping(item: dict[str, Any], key: str) -> dict[str, str]:
    value = item.get(key)
    if not isinstance(value, dict) or any(
        not isinstance(name, str) or not isinstance(state, str) for name, state in value.items()
    ):
        raise ValueError(f"snapshot field {key} must be a string mapping")
    return dict(value)


def _integer_mapping(item: dict[str, Any], key: str) -> dict[str, int]:
    value = item.get(key)
    if not isinstance(value, dict) or any(
        not isinstance(name, str)
        or isinstance(number, bool)
        or not isinstance(number, int)
        or number < 0
        for name, number in value.items()
    ):
        raise ValueError(f"snapshot field {key} must map strings to non-negative integers")
    return dict(value)


def _string_list(item: dict[str, Any], key: str) -> list[str]:
    value = item.get(key)
    if not isinstance(value, list) or any(not isinstance(entry, str) for entry in value):
        raise ValueError(f"snapshot field {key} must be a string list")
    return list(value)


def _integer_list(item: dict[str, Any], key: str, *, minimum: int) -> list[int]:
    value = item.get(key)
    if not isinstance(value, list) or any(
        isinstance(entry, bool) or not isinstance(entry, int) or entry < minimum for entry in value
    ):
        raise ValueError(f"snapshot field {key} must be an integer list")
    return list(value)


def _integer_set(item: dict[str, Any], key: str) -> set[int]:
    return set(_integer_list(item, key, minimum=0))
