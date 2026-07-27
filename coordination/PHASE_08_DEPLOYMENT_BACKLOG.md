# Phase 08 Deployment and Polish Backlog

## Objective

Make OpsPilot reproducibly buildable, observable, and reviewable from a clean
repository checkout without weakening its simulator, approval, or no-spend
boundaries.

## Model and Service Spending Boundary

- Use only the current included Codex allowance for engineering work.
- Claude may be used only through a callable subscription-authenticated Claude
  Code surface. Do not use Anthropic API billing.
- Keep Antigravity unused until its included allowance and callable interface
  are both known.
- Do not enable paid cloud resources, metered APIs, overages, or billing
  fallbacks.

## Workstream A — Backend Production Runtime

- Update runtime version reporting to 0.8.0.
- Add structured request logging with request IDs and secret-safe fields.
- Keep liveness independent from dependencies and make readiness verify
  configured database connectivity.
- Validate environment name, log level, and production-safe control settings.
- Add negative tests for unsafe or partial production configuration.
- Provide a non-root, health-checked backend container.

## Workstream B — Frontend and Local Stack

- Provide a reproducible frontend production container/build target.
- Add a root Compose stack for API, PostgreSQL, and frontend.
- Use health-based dependency ordering and named persistent database storage.
- Keep all credentials supplied through environment variables or Compose
  interpolation; commit no real secret.
- Add Docker ignore rules and local validation helpers.

## Workstream C — Continuous Integration

- Add GitHub Actions for Python 3.12 lint, format, strict type checking, and
  tests.
- Add Node 22/pnpm frontend lint, production build, and rendered-route tests.
- Add container/Compose configuration validation where Docker is available.
- Use least-privilege workflow permissions, concurrency cancellation, pinned
  action major versions, and dependency caches without secrets.

## Lead Integration and Documentation

- Add deployment architecture, setup, environment, health, logging, backup,
  rollback, and troubleshooting documentation.
- Add a deterministic demo script and truthful portfolio handoff.
- Run Docker/Compose validation when a local daemon is available.
- Build and test both application surfaces from repository source.
- Attempt private Sites publication only when its connector is available.
- Do not claim a cloud deployment that was not completed.

## Exit Criteria

- A clean checkout can run the documented local stack.
- CI configuration covers every required Python and frontend quality gate.
- Liveness and readiness have distinct, tested semantics.
- Logs are structured, correlated, and do not contain configured secrets.
- Container processes do not run as root in their final images.
- Setup and environment documentation is complete and reproducible.
- Any unavailable external deployment remains an explicit blocker rather than a
  claimed result.

## Completion status — 2026-07-27

- Implemented: runtime validation, observability, health semantics, containers,
  migration service, Compose, CI, operator documentation, and demo script.
- Verified: 292 Python tests, 87.87% branch-aware coverage, frontend
  lint/build/render, standalone emission, gateway smoke, demo read path, and
  static Compose configuration. Docker subsequently built both application
  images, initialized PostgreSQL through the migration service, passed
  health/proxy/hardening/log-redaction smoke checks, and preserved the named
  volume across a down/up cycle.
- Independently reviewed: Claude Code Sonnet reported no P0/P1 defect.
- Externally blocked: hosted CI execution (no Git remote/push in this session)
  and Sites publication (connector unavailable).
