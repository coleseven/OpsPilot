"""Determinism and sensitivity tests for evaluation provenance digests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
from uuid import UUID

from backend.evaluation.provenance import (
    canonical_json_digest,
    file_digest,
    runbook_index_digest,
    simulator_state_digest,
)
from backend.models.base import ContractModel
from backend.retrieval import LocalRunbookIndex
from simulator import Simulator

RUNBOOK_ROOT = Path(__file__).parents[1] / "knowledge" / "runbooks"


@dataclass(frozen=True)
class _ExampleDataclass:
    identifier: UUID
    observed_at: datetime


class _ExampleModel(ContractModel):
    address: object
    observed_on: date


def test_canonical_mapping_and_set_order_do_not_change_digest() -> None:
    first = {
        "mapping": {"beta": 2, "alpha": 1},
        "set": {"third", "first", "second"},
    }
    second = {
        "set": {"second", "third", "first"},
        "mapping": {"alpha": 1, "beta": 2},
    }

    assert canonical_json_digest(first) == canonical_json_digest(second)


def test_canonical_normalization_supports_contract_types() -> None:
    identifier = UUID("a15b6a60-2e7b-45da-9d04-e138bbef73d6")
    instant = datetime(2026, 7, 27, 12, 30, tzinfo=UTC)
    first = {
        "model": _ExampleModel(
            address=ip_address("2001:0db8::1"),
            observed_on=date(2026, 7, 27),
        ),
        "record": _ExampleDataclass(identifier, instant),
        "sequence": [identifier, ip_address("10.20.0.10")],
    }
    second = {
        "sequence": [identifier, ip_address("10.20.0.10")],
        "record": _ExampleDataclass(
            identifier,
            datetime(
                2026,
                7,
                27,
                8,
                30,
                tzinfo=timezone(-timedelta(hours=4)),
            ),
        ),
        "model": _ExampleModel(
            observed_on=date(2026, 7, 27),
            address=ip_address("2001:db8:0:0:0:0:0:1"),
        ),
    }

    assert canonical_json_digest(first) == canonical_json_digest(second)


def test_same_fault_has_same_digest_in_separate_simulators() -> None:
    first = Simulator()
    second = Simulator()
    first.inject_fault("stale_dns_record")
    second.inject_fault("stale_dns_record")

    assert simulator_state_digest(first) == simulator_state_digest(second)


def test_different_fault_or_revision_changes_state_digest() -> None:
    stale_dns = Simulator()
    stopped_sql = Simulator()
    stale_dns.inject_fault("stale_dns_record")
    stopped_sql.inject_fault("sql_service_stopped")

    assert simulator_state_digest(stale_dns) != simulator_state_digest(stopped_sql)

    before_reset = simulator_state_digest(stale_dns)
    stale_dns.reset()
    assert simulator_state_digest(stale_dns) != before_reset


def test_pure_diagnostics_do_not_change_state_digest() -> None:
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")
    before = simulator_state_digest(simulator)

    simulator.resolve_hostname(hostname="sql.internal")
    simulator.get_asset(asset_id=UUID("10000000-0000-4000-8000-000000000005"))
    simulator.search_runbooks(query="stale hostname record", limit=3)

    assert simulator_state_digest(simulator) == before


def test_state_changing_mutation_changes_digest() -> None:
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")
    before = simulator_state_digest(simulator)

    simulator.update_dns_record(hostname="sql.internal", new_ip="10.20.0.10")

    assert simulator_state_digest(simulator) != before


def test_runbook_index_digest_is_stable_across_independent_loads() -> None:
    first = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    second = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)

    assert runbook_index_digest(first) == runbook_index_digest(second)


def test_file_digest_tracks_exact_bytes(tmp_path: Path) -> None:
    first = tmp_path / "first.bin"
    second = tmp_path / "second.bin"
    first.write_bytes(b"OpsPilot benchmark\n")
    second.write_bytes(b"OpsPilot benchmark\n")

    assert file_digest(first) == file_digest(second)

    second.write_bytes(b"OpsPilot benchmark changed\n")
    assert file_digest(first) != file_digest(second)
