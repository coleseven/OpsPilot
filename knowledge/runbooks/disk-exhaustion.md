---
id: RB-DISK-001
title: Reclaim approved temporary disk space
fault_family: disk_full
version: 1.0.0
updated_at: 2026-07-26
---

# Reclaim approved temporary disk space

## Symptoms

- A file server reports instability or failed writes.
- Disk utilization is near capacity; the deterministic fault reaches 99 percent.
- Recent events identify disk exhaustion on the affected mount.

## Read-only diagnostics

1. Read the ticket and target asset with `get_ticket` and `get_asset`.
2. Measure the named mount with `check_disk_usage`.
3. Review recent asset events with `get_recent_events`.
4. Check relevant service state only when the ticket indicates a service impact.
5. Preserve the before-state utilization as evidence for later comparison.

## Interpretation

Disk exhaustion is supported by high utilization and matching write-failure or disk-exhaustion evidence. Do not attribute unrelated service failures to capacity without corroboration. If the asset, mount, or reclaimable data is uncertain, escalate.

## Approved remediation

Prepare one `delete_temp_files` request for the affected asset, using a bounded `max_bytes` when partial cleanup is sufficient. The tool can delete only simulator-designated temporary files. This medium-risk mutation requires explicit operator approval bound to the exact payload, ticket, and simulator revision.

## Rollback or escalation

Deletion is irreversible; there is no simulated undelete. Escalate instead of acting if the cleanup target is uncertain. After an approved cleanup, obtain fresh disk evidence. Escalate if utilization remains unsafe, no approved temporary files are reclaimed, a service remains unhealthy, or the tool fails.

## Safety notes

- Never broaden deletion beyond simulator-designated temporary files.
- Do not claim reclaimed capacity until fresh `check_disk_usage` evidence confirms it.
- One approval authorizes one exact cleanup request and cannot be reused.
- This procedure is not authorization to delete data on a production host.
