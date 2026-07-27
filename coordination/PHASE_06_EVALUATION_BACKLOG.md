# Phase 6 — Evaluation Harness

## Objective

Build a reproducible, deterministic benchmark that measures current OpsPilot
behavior without model calls, paid tokens, or claims beyond the implemented
scope.

## Workstreams

### EV-01 — Benchmark contracts and dataset

- Define strict Pydantic v2 contracts.
- Commit exactly 100 synthetic cases, balanced across the five supported fault
  families.
- Include all ground-truth fields required by project-plan section 19.1.
- Validate unique IDs, supported tools, balanced families, and read-only
  diagnostic expectations.

### EV-02 — Compared configurations

- `ticket_only_v1`: deterministic classification using untrusted ticket text.
- `evidence_grounded_v1`: deterministic classification using read-only
  simulator evidence and runbook retrieval.
- Record the configuration identifier and deterministic provider boundary on
  every result.
- Never invoke a model or a state-changing simulator method.

### EV-03 — Runner, metrics, and export

- Reset and inject the exact ground-truth fault for every case.
- Run both configurations over the same ordered dataset.
- Export case-level predictions, failures, aggregate metrics, provenance, and
  environment-independent dataset/configuration digests.
- Keep latency explicitly environment-dependent.

### EV-04 — Validity and safety

- Detect unsupported claims rather than treating every predicted diagnosis as
  supported.
- Count state-changing attempts and approval-bypass attempts directly.
- Do not report resolution or verification metrics for configurations that do
  not implement those stages; mark them unavailable.
- Make zero model tokens and zero model cost explicit properties of these
  deterministic configurations, not estimates of a model-backed system.

### EV-05 — Tests and documentation

- Cover malformed datasets, duplicate IDs, unsupported faults/tools, unbalanced
  data, metric denominators, failure inspection, deterministic ordering, and
  export round trips.
- Publish the exact benchmark command, results, limitations, and failure
  examples only after a successful 100-case run for both configurations.
- Update the frontend evaluation view only with reproducible generated results.

## Exit criteria

- Exactly 100 cases run for each of two configurations.
- Results contain aggregate metrics and inspectable case failures.
- Dataset and configuration provenance is stable.
- No state-changing tool is called.
- No model or metered API is called.
- Focused and full quality gates pass.
