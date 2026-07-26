from __future__ import annotations

from simulator import FAULT_SCENARIOS, Simulator
from simulator.core import ASSET_IDS


def test_healthy_baseline_is_reproducible() -> None:
    simulator = Simulator()
    first_dns = simulator.resolve_hostname(hostname="sql.internal")
    first_metrics = simulator.query_system_metrics(asset_id=ASSET_IDS["INTRANET-WEB-01"])

    simulator.inject_fault("high_cpu")
    simulator.reset()

    assert simulator.active_fault is None
    assert len(simulator.assets) == 7
    assert simulator.resolve_hostname(hostname="sql.internal") == first_dns
    assert simulator.query_system_metrics(asset_id=ASSET_IDS["INTRANET-WEB-01"]) == first_metrics


def test_exactly_five_fault_scenarios_are_supported() -> None:
    assert FAULT_SCENARIOS == (
        "stale_dns_record",
        "sql_service_stopped",
        "disk_full",
        "high_cpu",
        "dns_server_unreachable",
    )


def test_stale_dns_fault_and_repair() -> None:
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")

    stale = simulator.resolve_hostname(hostname="sql.internal")
    assert stale["resolved"] is True
    assert stale["ip_address"] == "10.20.0.110"

    repair = simulator.update_dns_record(
        hostname="sql.internal",
        new_ip="10.20.0.10",
    )

    assert repair["success"] is True
    assert simulator.resolve_hostname(hostname="sql.internal")["ip_address"] == ("10.20.0.10")


def test_stopped_sql_service_fault_and_repair() -> None:
    simulator = Simulator()
    sql_id = ASSET_IDS["SQL-SERVER-01"]
    simulator.inject_fault("sql_service_stopped")

    assert simulator.check_service_status(asset_id=sql_id, service_name="sql")["state"] == "stopped"
    assert simulator.check_port(asset_id=sql_id, port=1433)["reachable"] is False

    repair = simulator.restart_service(asset_id=sql_id, service_name="sql")

    assert repair["success"] is True
    assert (
        simulator.check_service_status(asset_id=sql_id, service_name="mssqlserver")["state"]
        == "running"
    )
    assert simulator.check_port(asset_id=sql_id, port=1433)["reachable"] is True


def test_disk_full_fault_and_bounded_cleanup() -> None:
    simulator = Simulator()
    file_server_id = ASSET_IDS["FILE-SERVER-01"]
    simulator.inject_fault("disk_full")

    before = simulator.check_disk_usage(asset_id=file_server_id)
    assert before["utilization_percent"] == 99.0

    first_cleanup = simulator.delete_temp_files(
        asset_id=file_server_id,
        max_bytes=10 * 1024**3,
    )
    after_first = simulator.check_disk_usage(asset_id=file_server_id)
    assert first_cleanup["deleted_files"] == 1
    assert first_cleanup["reclaimed_bytes"] == 10 * 1024**3
    assert after_first["utilization_percent"] == 89.0

    final_cleanup = simulator.delete_temp_files(asset_id=file_server_id)
    after_final = simulator.check_disk_usage(asset_id=file_server_id)
    assert final_cleanup["deleted_files"] == 2
    assert after_final["utilization_percent"] == 70.0


def test_high_cpu_fault_and_process_restart() -> None:
    simulator = Simulator()
    web_id = ASSET_IDS["INTRANET-WEB-01"]
    simulator.inject_fault("high_cpu")

    assert simulator.query_system_metrics(asset_id=web_id)["cpu_percent"] == 96.0

    repair = simulator.restart_process(
        asset_id=web_id,
        process_name="intranet-worker",
    )

    assert repair["success"] is True
    assert simulator.query_system_metrics(asset_id=web_id)["cpu_percent"] == 24.0


def test_unreachable_dns_fault_and_service_restart() -> None:
    simulator = Simulator()
    dns_id = ASSET_IDS["DNS-SERVER-01"]
    simulator.inject_fault("dns_server_unreachable")

    failed_resolution = simulator.resolve_hostname(hostname="sql.internal")
    assert failed_resolution["resolved"] is False
    assert failed_resolution["error"]["code"] == "simulator_unavailable"
    assert simulator.check_port(asset_id=dns_id, port=53)["reachable"] is False

    repair = simulator.restart_service(asset_id=dns_id, service_name="dns")

    assert repair["success"] is True
    assert simulator.resolve_hostname(hostname="sql.internal")["resolved"] is True
    assert simulator.check_port(asset_id=dns_id, port=53)["reachable"] is True


def test_runbook_search_and_events_are_deterministic() -> None:
    simulator = Simulator()
    simulator.inject_fault("high_cpu")
    web_id = ASSET_IDS["INTRANET-WEB-01"]

    matches = simulator.search_runbooks(query="high cpu process", limit=2)["matches"]
    events = simulator.get_recent_events(asset_id=web_id, limit=1)["events"]

    assert matches[0]["runbook_id"] == "RB-CPU-001"
    assert matches[0]["citation"].startswith("runbook://RB-CPU-001/")
    assert len(matches[0]["content_digest"]) == 64
    assert matches[0]["untrusted_content"] is True
    assert events[0]["event_type"] == "high_cpu"
