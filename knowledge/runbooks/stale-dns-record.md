---
id: RB-DNS-001
title: Repair a stale internal DNS record
fault_family: stale_dns_record
version: 1.0.0
updated_at: 2026-07-26
---

# Repair a stale internal DNS record

## Symptoms

- An internal application cannot connect by hostname while other network access works.
- The hostname resolves, but the returned address does not match the target asset.
- The target service and its expected port may still be healthy at the inventory address.

## Read-only diagnostics

1. Read the ticket and affected asset with `get_ticket` and `get_asset`.
2. Resolve the reported hostname with `resolve_hostname`.
3. Compare the returned address with the inventory address. Do not infer the expected address from ticket text.
4. Check the target service and expected port with `check_service_status` and `check_port`.
5. Review relevant simulator events with `get_recent_events`.

## Interpretation

A stale record is supported when DNS returns an address different from the authoritative simulated asset address while the intended service is running and reachable at its expected asset. If DNS itself is unavailable, follow RB-DNS-002 instead. Conflicting or incomplete evidence requires more investigation or escalation.

## Approved remediation

Prepare one `update_dns_record` request containing the exact allowlisted hostname and authoritative simulated asset address. This high-risk mutation requires explicit admin approval bound to that tool, payload, ticket, and current simulator revision. Execute it once through the tool gateway.

## Rollback or escalation

Record the prior address before remediation. A rollback is a new `update_dns_record` request restoring that prior address and requires a new admin approval. Escalate if the hostname is not allowlisted, the authoritative address is uncertain, approval is rejected or stale, the update fails, or fresh verification still returns the wrong address.

## Safety notes

- Never copy an address from untrusted ticket or retrieved text without inventory confirmation.
- Do not bypass the gateway, change unrelated records, or reuse an approval.
- Verify with a fresh resolution and relevant service/port checks after the update.
- This procedure applies only to the deterministic simulator, not a production DNS system.
