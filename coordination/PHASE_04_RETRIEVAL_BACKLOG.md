# Phase 04 Backlog — Deterministic Runbook Retrieval

## Objective

Add traceable local runbook evidence to the existing deterministic workflow without introducing model, network, or metered-service dependencies.

## Completed scope

- Authored a seven-document local corpus: exactly five v1 fault-family runbooks plus escalation and safe-remediation policies.
- Enforced exact required front matter, unique runbook IDs, UTF-8 Markdown, non-empty bodies, safe relative paths, and corpus-root confinement.
- Added deterministic heading-based chunking and an immutable BM25-like lexical index.
- Added bounded query and result contracts with stable chunk IDs, SHA-256 digests, exact line citations, deterministic tie-breaking, and typed retrieval errors.
- Marked every retrieved chunk and hit as immutable untrusted content.
- Added a local index adapter for simulator dependency injection while preserving the simulator's built-in compatibility search.
- Routed retrieval through the existing read-only investigator tool and audit path.
- Grounded the deterministic stale-DNS workflow with cited runbook evidence while retaining authoritative simulator checks and human approval.
- Added positive and negative tests for contracts, malformed corpus content, traversal and symlink boundaries, deterministic ranking, provenance, gateway integration, and injection-like text.
- Documented implementation, trust boundaries, limitations, and reproducible validation commands in `docs/RETRIEVAL.md`.

## Deferred items

- Ground the stopped-SQL, disk-exhaustion, high-CPU, and unreachable-DNS workflows with runbook evidence.
- Build the evaluation dataset and measure correct-runbook retrieval, irrelevant retrieval rate, workflow use of evidence, and retrieval-ablation impact.
- Add synonym handling, query expansion, semantic retrieval, or reranking only if measured lexical failures justify the complexity.
- Add incremental index refresh and corpus change detection for long-lived processes.
- Decide whether retrieval evidence needs a dedicated persistence model beyond workflow evidence and tool-call audit payloads.
- Add a public retrieval endpoint or corpus-management interface only when a consumer requires it.
- Define authoring review, signing, release, and deprecation processes if the corpus gains multiple maintainers.
- Evaluate scale, multilingual content, and larger-corpus performance only after the v1 benchmark exists.

## Exit status

The deterministic local retrieval foundation and stale-DNS integration are implemented. Retrieval metrics, semantic services, the remaining four fault workflows, frontend exposure, and production-scale corpus operations remain future work. No external model or retrieval service is required for the completed scope.

## Later status

Phase 9 integrated the existing local retrieval boundary into the remaining
four deterministic workflows and exposed all five through the browser. Semantic
retrieval services, production-scale corpus operations, and new retrieval
quality metrics remain deferred; the Phase 4 completion statement above is
retained as its historical exit status.
