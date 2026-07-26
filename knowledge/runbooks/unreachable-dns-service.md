---
id: RB-DNS-002
title: Restore the internal DNS service
fault_family: dns_server_unreachable
version: 1.0.0
updated_at: 2026-07-26
---

# Restore the internal DNS service

## Symptoms

- Internal hostname resolution fails with a simulator-unavailable error.
- The DNS service on DNS-SERVER-01 is unreachable.
- Simulated TCP port 53 is not reachable.

## Read-only diagnostics

1. Read the ticket and DNS asset with `get_ticket` and `get_asset`.
2. Attempt the relevant lookup with `resolve_hostname` and retain its structured error.
3. Check the `dns` service with `check_service_status`.
4. Check port 53 with `check_port`.
5. Review DNS server events with `get_recent_events`.

## Interpretation

An unreachable DNS service is supported when resolution reports simulator unavailability, the DNS service is not running normally, and port 53 is unreachable. A successful resolution returning the wrong address points to a stale record instead. Mixed evidence requires escalation.

## Approved remediation

Prepare one `restart_service` request for the DNS asset and `dns` service. This medium-risk mutation requires explicit operator approval bound to the exact tool, payload, ticket, and current simulator revision. Execute it once through the gateway.

## Rollback or escalation

There is no safe automatic rollback for a service restart. Escalate if approval is rejected or stale, the service is missing, the restart fails, or fresh resolution, service, and port checks do not all recover.

## Safety notes

- Do not modify DNS records when the resolver service itself is unavailable.
- Do not retry mutations without new evidence and a new approval.
- Verify recovery with a fresh lookup plus service and port checks.
- This procedure targets only the deterministic simulator.
