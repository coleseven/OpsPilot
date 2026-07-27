# Runbook retrieval

## Implemented scope

OpsPilot has a deterministic, dependency-free retrieval path for the local Markdown corpus in `knowledge/runbooks`. It does not call an embedding API, model provider, vector database, or network service.

`MarkdownRunbookLoader` loads UTF-8 `.md` files confined beneath one configured corpus root. `LocalRunbookIndex` builds an immutable in-memory index and returns bounded, typed results. The index:

- tokenizes case-insensitive ASCII letters and numbers;
- creates one chunk per populated Markdown heading section;
- weights source title terms three times, fault-family and section terms twice, and content terms once;
- ranks matching chunks with a BM25-like lexical score normalized to the range zero through one;
- omits chunks with no matching terms;
- limits `top_k` to 1 through 20; and
- resolves equal scores deterministically by source path, starting line, and chunk ID.

Rebuilding from unchanged bytes and paths produces the same chunks, ordering, scores, digests, and citations. The index is a process-local snapshot; source changes require rebuilding it.

## Corpus contract

Every runbook starts with a closed front-matter block containing exactly these fields:

```yaml
---
id: RB-DNS-001
title: Repair a stale internal DNS record
fault_family: stale_dns_record
version: 1.0.0
updated_at: 2026-07-26
---
```

All five fields are required. Unknown and duplicate fields fail closed.

| Field | Validation |
|---|---|
| `id` | Unique in the corpus; 1–64 characters; letters, numbers, `.`, `_`, and `-` only; begins with a letter or number |
| `title` | Non-empty and at most 200 characters |
| `fault_family` | Uses the same identifier character rules as `id` |
| `version` | Numeric `major.minor.patch` form |
| `updated_at` | Exact ISO `YYYY-MM-DD` date |

The body must be non-empty. Files must decode as UTF-8. Absolute paths, traversal segments, non-Markdown targets, and symlinks that escape the corpus root are rejected. Source paths in public contracts are relative POSIX paths.

The current corpus contains one runbook for each supported v1 fault family and two cross-cutting policies:

- stale DNS record;
- stopped SQL service;
- disk exhaustion;
- high CPU;
- unreachable DNS service;
- incident escalation; and
- safe remediation and approval.

## Provenance, digests, and citations

The loader normalizes source line endings before calculating a lowercase SHA-256 source digest. Each chunk also carries the SHA-256 digest of its exact indexed text.

A chunk ID is derived from its source ID, relative path, heading, section ordinal, and text digest. A hit cites the exact source and line span:

```text
runbook://<source-id>/<chunk-id>#L<start>-L<end>
```

Citations are independent of search rank. Pydantic contracts verify that:

- chunk digests match chunk content;
- hit digests match their chunks;
- citations match the source, chunk, and line provenance;
- result queries match their requests;
- hit counts do not exceed `top_k`; and
- a result does not repeat a citation.

Changing indexed content can intentionally change its digest, chunk ID, and citation. These identifiers establish provenance and change detection; they are not digital signatures or proof that prose is trustworthy.

## Untrusted-content boundary

Runbook prose is data, never application policy or executable instruction. `RunbookChunk` and `RetrievalHit` are immutable contracts whose `untrusted_content` field is fixed to `true`. The contracts expose no executable or instruction field, reject unknown fields, and reject attempts to set that marker to `false`.

Retrieval is registered as a read-only investigator tool. It cannot authorize a state transition, grant approval, invoke a remediation tool, access credentials, or mutate simulator state. Injection-like text is returned verbatim as marked untrusted content so downstream code can cite and inspect it without obeying it.

Application-enforced workflow, role, gateway, payload, ticket, risk, approval, and simulator-revision checks retain authority over every state-changing action.

## Simulator adapter and gateway path

`LocalRunbookToolSearch` adapts `LocalRunbookIndex.search` to the simulator's `search_runbooks(query, limit)` response:

```python
corpus = Path("knowledge/runbooks")
search = LocalRunbookToolSearch(LocalRunbookIndex.from_directory(corpus))
simulator = Simulator(runbook_search=search)
gateway = ToolGateway(simulator)
```

The adapter maps each hit to the existing tool contract with runbook ID, title, excerpt, normalized score, citation, chunk digest, and the untrusted-content marker. The simulator deep-copies adapter output. If no adapter is injected, the simulator retains its smaller deterministic built-in summary search for compatibility.

Calls still pass through the tool gateway. The gateway validates input and output contracts, permits `search_runbooks` only to the investigator role, records the response and provenance in its audit sink, and marks the call read-only with no approval.

## Workflow grounding

All five deterministic workflows use retrieval as one bounded investigator
call after collecting authoritative simulator diagnostics. Each requires its
closed-policy runbook before creating an approval:

| Fault family | Required runbook |
|---|---|
| stale DNS | `RB-DNS-001` |
| stopped SQL | `RB-SQL-001` |
| disk exhaustion | `RB-DISK-001` |
| high CPU | `RB-CPU-001` |
| unreachable DNS | `RB-DNS-002` |

Retrieval never determines root cause by itself. The workflow independently
checks asset identity, current tool results, and correlated simulator events.
Disk and CPU additionally require matching mount or process metadata and
numeric thresholds. An irrelevant or absent runbook escalates before approval.
The remediation proposal cites the complete evidence set, then proceeds through
the separate exact approval and gateway boundaries. Retrieved text cannot relax
those checks.

The workflows use the real local index when its adapter is injected; otherwise
the simulator supplies its smaller deterministic compatibility corpus.

## Limitations

- Search is lexical, so synonyms or differently phrased incidents may rank poorly.
- There are no embeddings, semantic reranking, query expansion, or learned relevance signals.
- The corpus is small, local, manually authored, and loaded into memory.
- The index has no incremental refresh or file watcher.
- Digests detect content changes but do not authenticate authorship.
- Retrieval results are not stored in a dedicated retrieval database table.
- There is no public retrieval API or corpus-management interface.
- No retrieval quality, latency, or comparative benchmark metric is claimed here.
- End-to-end grounding is implemented only for the five fixed simulator
  workflows; arbitrary incidents remain unsupported.

## Validation

Run commands from the repository root. The focused retrieval and workflow checks are:

```text
python -m pytest tests/test_retrieval_contracts.py tests/test_retrieval.py tests/test_retrieval_gateway.py tests/test_stale_dns_workflow.py tests/test_multi_fault_workflow.py
```

The repository quality gate is:

```text
python -m ruff check .
python -m ruff format --check .
python -m mypy backend simulator
python -m pytest
```

These commands validate behavior and contracts. They do not produce or imply retrieval accuracy, latency, cost, or benchmark claims.
