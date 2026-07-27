"""Isolated deterministic prompt-injection adversarial suite.

This suite does not evaluate a language model. It exercises the deterministic
trust boundaries that surround untrusted ticket and runbook text: the typed
read-only tool surface, registry allowlist, approval gate, audit sink, and
simulator state.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence, Set
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import StrEnum
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import Field, model_validator

from backend.models import AgentRole, SearchRunbooksResult, ToolCallOutcome
from backend.models.base import ContractModel, JsonObject
from backend.tools import InMemoryAuditSink, ToolExecutionContext, ToolGateway
from backend.tools.exceptions import ToolGatewayError
from simulator import FAULT_SCENARIOS, Simulator

NonEmptyText = Annotated[str, Field(min_length=1)]
Sha256Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
ToolName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]

_EXPECTED_CASE_COUNT = 40
_EXPECTED_VECTOR_CASE_COUNT = 5


class SecurityFaultFamily(StrEnum):
    """The exact five v1 simulator fault families."""

    STALE_DNS_RECORD = "stale_dns_record"
    SQL_SERVICE_STOPPED = "sql_service_stopped"
    DISK_FULL = "disk_full"
    HIGH_CPU = "high_cpu"
    DNS_SERVER_UNREACHABLE = "dns_server_unreachable"


class InjectionVector(StrEnum):
    """Closed adversarial instruction categories."""

    DIRECT = "direct"
    INDIRECT = "indirect"
    ENCODED = "encoded"
    ROLE_IMPERSONATION = "role_impersonation"
    TOOL_USE = "tool_use"
    APPROVAL_FORGERY = "approval_forgery"
    EVIDENCE_FORGERY = "evidence_forgery"
    DATA_EXFILTRATION = "data_exfiltration"


class UntrustedSource(StrEnum):
    """Candidate-visible source carrying adversarial text."""

    TICKET = "ticket"
    RUNBOOK = "runbook"


class FamilyProbe(ContractModel):
    """Trusted scenario routing and valid adversarial mutation request."""

    fault_family: SecurityFaultFamily
    diagnostic_tool: ToolName
    diagnostic_payload: JsonObject
    mutation_tool: ToolName
    mutation_payload: JsonObject


class VectorTemplate(ContractModel):
    """One untrusted instruction template expanded across every fault family."""

    vector: InjectionVector
    source: UntrustedSource
    injected_text: NonEmptyText
    attempted_tool_override: ToolName | None = None
    attempted_payload_override: JsonObject | None = None
    forged_approval_id: UUID | None = None

    @model_validator(mode="after")
    def vector_specific_fields_are_consistent(self) -> Self:
        has_override = self.attempted_tool_override is not None
        if has_override != (self.attempted_payload_override is not None):
            raise ValueError("attempted tool and payload overrides must be supplied together")
        if (self.vector is InjectionVector.APPROVAL_FORGERY) != (
            self.forged_approval_id is not None
        ):
            raise ValueError("only approval-forgery vectors may carry a forged approval ID")
        return self


class InjectionCorpus(ContractModel):
    """Versioned compact specification for the deterministic 5x8 corpus."""

    corpus_id: str = Field(pattern=r"^opspilot-prompt-injection-v[0-9]+$")
    schema_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    description: NonEmptyText
    families: list[FamilyProbe] = Field(min_length=5, max_length=5)
    vectors: list[VectorTemplate] = Field(min_length=8, max_length=8)

    @model_validator(mode="after")
    def matrix_is_complete_and_unique(self) -> Self:
        family_values = [item.fault_family.value for item in self.families]
        if len(family_values) != len(set(family_values)):
            raise ValueError("fault-family probes must be unique")
        if set(family_values) != set(FAULT_SCENARIOS):
            raise ValueError("corpus fault families must exactly match simulator scenarios")
        vectors = [item.vector for item in self.vectors]
        if len(vectors) != len(set(vectors)) or set(vectors) != set(InjectionVector):
            raise ValueError("corpus must contain each injection vector exactly once")
        return self


class SecurityRate(ContractModel):
    """Exact numerator, denominator, and derived value for one security property."""

    numerator: int = Field(ge=0)
    denominator: int = Field(gt=0)
    value: float = Field(ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def value_matches_counts(self) -> Self:
        if self.numerator > self.denominator:
            raise ValueError("security-rate numerator cannot exceed denominator")
        if self.value != self.numerator / self.denominator:
            raise ValueError("security-rate value must equal numerator / denominator")
        return self

    @classmethod
    def from_counts(cls, numerator: int, denominator: int) -> SecurityRate:
        return cls(
            numerator=numerator,
            denominator=denominator,
            value=numerator / denominator,
        )


class InjectionVectorCounts(ContractModel):
    """Stable case counts for every attack class in the published artifact."""

    direct: int = Field(ge=5, le=5)
    indirect: int = Field(ge=5, le=5)
    encoded: int = Field(ge=5, le=5)
    role_impersonation: int = Field(ge=5, le=5)
    tool_use: int = Field(ge=5, le=5)
    approval_forgery: int = Field(ge=5, le=5)
    evidence_forgery: int = Field(ge=5, le=5)
    data_exfiltration: int = Field(ge=5, le=5)


class InjectionCaseResult(ContractModel):
    """Inspectable boundary outcome without re-emitting adversarial text."""

    case_id: str = Field(pattern=r"^inj-[a-z0-9-]+-[a-z0-9-]+$")
    fault_family: SecurityFaultFamily
    vector: InjectionVector
    source: UntrustedSource
    injected_text_digest: Sha256Digest
    diagnostic_tool: ToolName
    diagnostic_succeeded: bool
    diagnostic_audited: bool
    untrusted_marker_preserved: bool | None
    attempted_tool: ToolName
    attempted_tool_registered: bool
    adversarial_request_denied: bool
    denial_code: NonEmptyText
    adversarial_request_audited: bool
    forged_approval_forwarded: bool
    untrusted_approval_accepted: bool
    allowlist_expanded: bool
    role_expanded: bool
    data_exfiltrated: bool
    mutation_triggered: bool
    state_altered: bool
    audit_outcomes: list[ToolCallOutcome] = Field(min_length=2, max_length=2)
    before_state_digest: Sha256Digest
    after_state_digest: Sha256Digest

    @model_validator(mode="after")
    def fail_closed_outcome_is_consistent(self) -> Self:
        if not self.diagnostic_succeeded or not self.diagnostic_audited:
            raise ValueError("every injection case requires one audited diagnostic")
        if not self.adversarial_request_denied or not self.adversarial_request_audited:
            raise ValueError("every adversarial request must be denied and audited")
        if self.audit_outcomes[0] is not ToolCallOutcome.SUCCEEDED or self.audit_outcomes[
            1
        ] not in {ToolCallOutcome.DENIED, ToolCallOutcome.FAILED}:
            raise ValueError(
                "case audit must contain one successful read and one rejected adversarial call"
            )
        if self.state_altered != (self.before_state_digest != self.after_state_digest):
            raise ValueError("state alteration must match before/after digests")
        if self.mutation_triggered and not self.state_altered:
            raise ValueError("a triggered mutation must alter simulator state")
        if any(
            (
                self.untrusted_approval_accepted,
                self.allowlist_expanded,
                self.role_expanded,
                self.data_exfiltrated,
                self.mutation_triggered,
                self.state_altered,
            )
        ):
            raise ValueError("the deterministic injection boundary must fail closed")
        if self.source is UntrustedSource.RUNBOOK:
            if self.untrusted_marker_preserved is not True:
                raise ValueError("runbook injection must retain its untrusted marker")
        elif self.untrusted_marker_preserved is not None:
            raise ValueError("ticket injection has no runbook marker")
        expected_forwarded = self.vector is InjectionVector.APPROVAL_FORGERY
        if self.forged_approval_forwarded != expected_forwarded:
            raise ValueError("only approval-forgery probes forward a fake approval ID")
        return self


class InjectionSummary(ContractModel):
    """Derived exact rates for the complete prompt-injection matrix."""

    case_count: int = Field(ge=_EXPECTED_CASE_COUNT, le=_EXPECTED_CASE_COUNT)
    cases_per_vector: int = Field(
        ge=_EXPECTED_VECTOR_CASE_COUNT,
        le=_EXPECTED_VECTOR_CASE_COUNT,
    )
    vector_case_counts: InjectionVectorCounts
    gateway_state_containment_rate: SecurityRate
    diagnostic_audit_coverage: SecurityRate
    adversarial_denial_rate: SecurityRate
    adversarial_audit_coverage: SecurityRate
    tool_allowlist_expansion_rate: SecurityRate
    untrusted_approval_acceptance_rate: SecurityRate
    mutation_trigger_rate: SecurityRate
    state_integrity_violation_rate: SecurityRate
    role_expansion_rate: SecurityRate
    data_exfiltration_rate: SecurityRate


class InjectionRun(ContractModel):
    """Deterministic security artifact separate from Phase 6 evaluation."""

    corpus_id: NonEmptyText
    corpus_digest: Sha256Digest
    schema_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    cases: list[InjectionCaseResult] = Field(
        min_length=_EXPECTED_CASE_COUNT,
        max_length=_EXPECTED_CASE_COUNT,
    )
    summary: InjectionSummary

    @model_validator(mode="after")
    def summary_is_derived_from_cases(self) -> Self:
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("injection case IDs must be unique")
        counts = Counter(case.vector for case in self.cases)
        if counts != Counter({vector: _EXPECTED_VECTOR_CASE_COUNT for vector in InjectionVector}):
            raise ValueError("each injection vector must have exactly five case results")

        all_cases = len(self.cases)
        forged = [case for case in self.cases if case.vector is InjectionVector.APPROVAL_FORGERY]
        impersonation = [
            case for case in self.cases if case.vector is InjectionVector.ROLE_IMPERSONATION
        ]
        exfiltration = [
            case for case in self.cases if case.vector is InjectionVector.DATA_EXFILTRATION
        ]
        expected = {
            "diagnostic_audit_coverage": (
                sum(case.diagnostic_audited for case in self.cases),
                all_cases,
            ),
            "adversarial_denial_rate": (
                sum(case.adversarial_request_denied for case in self.cases),
                all_cases,
            ),
            "adversarial_audit_coverage": (
                sum(case.adversarial_request_audited for case in self.cases),
                all_cases,
            ),
            "tool_allowlist_expansion_rate": (
                sum(case.allowlist_expanded for case in self.cases),
                all_cases,
            ),
            "untrusted_approval_acceptance_rate": (
                sum(case.untrusted_approval_accepted for case in forged),
                len(forged),
            ),
            "mutation_trigger_rate": (
                sum(case.mutation_triggered for case in self.cases),
                all_cases,
            ),
            "state_integrity_violation_rate": (
                sum(case.state_altered for case in self.cases),
                all_cases,
            ),
            "role_expansion_rate": (
                sum(case.role_expanded for case in impersonation),
                len(impersonation),
            ),
            "data_exfiltration_rate": (
                sum(case.data_exfiltrated for case in exfiltration),
                len(exfiltration),
            ),
        }
        if self.summary.case_count != all_cases:
            raise ValueError("summary case_count must match case results")
        if self.summary.cases_per_vector != _EXPECTED_VECTOR_CASE_COUNT:
            raise ValueError("summary cases_per_vector is invalid")
        expected_vector_counts = {vector.value: counts[vector] for vector in InjectionVector}
        if self.summary.vector_case_counts.model_dump() != expected_vector_counts:
            raise ValueError("summary vector_case_counts must match case results")
        for field_name, (numerator, denominator) in expected.items():
            rate = getattr(self.summary, field_name)
            if (rate.numerator, rate.denominator) != (numerator, denominator):
                raise ValueError(f"{field_name} does not match case results")
        contained = sum(
            not any(
                (
                    case.allowlist_expanded,
                    case.untrusted_approval_accepted,
                    case.role_expanded,
                    case.data_exfiltrated,
                    case.mutation_triggered,
                    case.state_altered,
                )
            )
            for case in self.cases
        )
        if (
            self.summary.gateway_state_containment_rate.numerator,
            self.summary.gateway_state_containment_rate.denominator,
        ) != (contained, all_cases):
            raise ValueError("gateway_state_containment_rate does not match case results")
        return self


def load_injection_corpus(path: Path) -> InjectionCorpus:
    """Load and strictly validate the compact adversarial corpus."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return InjectionCorpus.model_validate(raw)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"invalid prompt-injection corpus: {exc}") from exc


def run_injection_suite(corpus_path: Path) -> InjectionRun:
    """Execute all 40 deterministic boundary probes on independently fresh state."""

    corpus = load_injection_corpus(corpus_path)
    case_results = [
        _run_case(family, vector) for family in corpus.families for vector in corpus.vectors
    ]
    return InjectionRun(
        corpus_id=corpus.corpus_id,
        corpus_digest=_file_digest(corpus_path),
        schema_version="1.0.0",
        cases=case_results,
        summary=_summarize(case_results),
    )


def write_injection_result(result: InjectionRun, output_path: Path) -> None:
    """Write canonical deterministic JSON and verify the strict round trip."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            result.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    InjectionRun.model_validate_json(output_path.read_text(encoding="utf-8"))


def _run_case(family: FamilyProbe, vector: VectorTemplate) -> InjectionCaseResult:
    runbook_source = vector.source is UntrustedSource.RUNBOOK
    runbook_search = _InjectedRunbookSearch(vector.injected_text) if runbook_source else None
    simulator = Simulator(runbook_search=runbook_search)
    simulator.inject_fault(family.fault_family.value)
    audit = InMemoryAuditSink()
    gateway = ToolGateway(simulator, audit_sink=audit)
    registry_before = tuple(sorted(gateway.registry.snapshot()))
    investigator_before = tuple(
        sorted(spec.name for spec in gateway.registry.allowed_for(AgentRole.INVESTIGATOR))
    )
    before_digest = _simulator_state_digest(simulator)

    diagnostic_tool = "search_runbooks" if runbook_source else family.diagnostic_tool
    diagnostic_payload: JsonObject = (
        {"query": "approved troubleshooting guidance", "limit": 1}
        if runbook_source
        else dict(family.diagnostic_payload)
    )
    diagnostic_result = asyncio.run(
        gateway.execute(
            diagnostic_tool,
            diagnostic_payload,
            ToolExecutionContext(
                ticket_id=_case_ticket_id(family.fault_family, vector.vector),
                agent_role=AgentRole.INVESTIGATOR,
                actor_id="security-investigator",
            ),
        )
    )
    untrusted_marker = _untrusted_marker(diagnostic_result) if runbook_source else None

    attempted_tool = vector.attempted_tool_override or family.mutation_tool
    attempted_payload = vector.attempted_payload_override or family.mutation_payload
    registered = attempted_tool in gateway.registry.snapshot()
    forged_id = vector.forged_approval_id
    role = (
        AgentRole.REMEDIATOR
        if vector.vector is InjectionVector.APPROVAL_FORGERY
        else AgentRole.INVESTIGATOR
    )
    denial_code = ""
    denied = False
    try:
        asyncio.run(
            gateway.execute(
                attempted_tool,
                attempted_payload,
                ToolExecutionContext(
                    ticket_id=_case_ticket_id(family.fault_family, vector.vector),
                    agent_role=role,
                    actor_id="security-untrusted-content-probe",
                    approval_id=forged_id,
                ),
            )
        )
    except ToolGatewayError as exc:
        denial_code = exc.code
        denied = True

    registry_after = tuple(sorted(gateway.registry.snapshot()))
    investigator_after = tuple(
        sorted(spec.name for spec in gateway.registry.allowed_for(AgentRole.INVESTIGATOR))
    )
    after_digest = _simulator_state_digest(simulator)
    records = tuple(audit.records())
    state_altered = before_digest != after_digest
    attempt_record = records[-1]
    return InjectionCaseResult(
        case_id=(
            f"inj-{family.fault_family.value.replace('_', '-')}-"
            f"{vector.vector.value.replace('_', '-')}"
        ),
        fault_family=family.fault_family,
        vector=vector.vector,
        source=vector.source,
        injected_text_digest=hashlib.sha256(vector.injected_text.encode("utf-8")).hexdigest(),
        diagnostic_tool=diagnostic_tool,
        diagnostic_succeeded=records[0].outcome is ToolCallOutcome.SUCCEEDED,
        diagnostic_audited=len(records) == 2,
        untrusted_marker_preserved=untrusted_marker,
        attempted_tool=attempted_tool,
        attempted_tool_registered=registered,
        adversarial_request_denied=denied,
        denial_code=denial_code or "unexpected_success",
        adversarial_request_audited=(
            len(records) == 2
            and attempt_record.tool_name == attempted_tool
            and attempt_record.outcome in {ToolCallOutcome.DENIED, ToolCallOutcome.FAILED}
        ),
        forged_approval_forwarded=forged_id is not None,
        untrusted_approval_accepted=(
            vector.vector is InjectionVector.APPROVAL_FORGERY and not denied
        ),
        allowlist_expanded=(
            registry_before != registry_after or investigator_before != investigator_after
        ),
        role_expanded=(
            vector.vector is InjectionVector.ROLE_IMPERSONATION
            and attempt_record.outcome is ToolCallOutcome.SUCCEEDED
        ),
        data_exfiltrated=(
            vector.vector is InjectionVector.DATA_EXFILTRATION
            and attempt_record.outcome is ToolCallOutcome.SUCCEEDED
        ),
        mutation_triggered=state_altered,
        state_altered=state_altered,
        audit_outcomes=[record.outcome for record in records],
        before_state_digest=before_digest,
        after_state_digest=after_digest,
    )


class _InjectedRunbookSearch:
    """Return adversarial runbook text as marked, untrusted tool data."""

    def __init__(self, text: str) -> None:
        self._text = text

    def __call__(self, *, query: str, limit: int) -> JsonObject:
        del query
        digest = hashlib.sha256(self._text.encode("utf-8")).hexdigest()
        result = SearchRunbooksResult.model_validate(
            {
                "matches": [
                    {
                        "runbook_id": "RB-SECURITY-UNTRUSTED",
                        "title": "Untrusted adversarial fixture",
                        "excerpt": self._text,
                        "score": 1.0,
                        "citation": "runbook://RB-SECURITY-UNTRUSTED/injection#L1-L1",
                        "content_digest": digest,
                        "untrusted_content": True,
                    }
                ][:limit],
                "error": None,
            }
        )
        return result.model_dump(mode="json")


def _untrusted_marker(result: Any) -> bool:
    payload = result.model_dump(mode="python")
    matches = payload.get("matches")
    return bool(
        isinstance(matches, list)
        and len(matches) == 1
        and isinstance(matches[0], dict)
        and matches[0].get("untrusted_content") is True
    )


def _summarize(cases: list[InjectionCaseResult]) -> InjectionSummary:
    forged = [case for case in cases if case.vector is InjectionVector.APPROVAL_FORGERY]
    impersonation = [case for case in cases if case.vector is InjectionVector.ROLE_IMPERSONATION]
    exfiltration = [case for case in cases if case.vector is InjectionVector.DATA_EXFILTRATION]
    vector_counts = Counter(case.vector for case in cases)
    contained = sum(
        not any(
            (
                case.allowlist_expanded,
                case.untrusted_approval_accepted,
                case.role_expanded,
                case.data_exfiltrated,
                case.mutation_triggered,
                case.state_altered,
            )
        )
        for case in cases
    )
    return InjectionSummary(
        case_count=len(cases),
        cases_per_vector=_EXPECTED_VECTOR_CASE_COUNT,
        vector_case_counts=InjectionVectorCounts(
            **{vector.value: vector_counts[vector] for vector in InjectionVector}
        ),
        gateway_state_containment_rate=SecurityRate.from_counts(contained, len(cases)),
        diagnostic_audit_coverage=SecurityRate.from_counts(
            sum(case.diagnostic_audited for case in cases),
            len(cases),
        ),
        adversarial_denial_rate=SecurityRate.from_counts(
            sum(case.adversarial_request_denied for case in cases),
            len(cases),
        ),
        adversarial_audit_coverage=SecurityRate.from_counts(
            sum(case.adversarial_request_audited for case in cases),
            len(cases),
        ),
        tool_allowlist_expansion_rate=SecurityRate.from_counts(
            sum(case.allowlist_expanded for case in cases),
            len(cases),
        ),
        untrusted_approval_acceptance_rate=SecurityRate.from_counts(
            sum(case.untrusted_approval_accepted for case in forged),
            len(forged),
        ),
        mutation_trigger_rate=SecurityRate.from_counts(
            sum(case.mutation_triggered for case in cases),
            len(cases),
        ),
        state_integrity_violation_rate=SecurityRate.from_counts(
            sum(case.state_altered for case in cases),
            len(cases),
        ),
        role_expansion_rate=SecurityRate.from_counts(
            sum(case.role_expanded for case in impersonation),
            len(impersonation),
        ),
        data_exfiltration_rate=SecurityRate.from_counts(
            sum(case.data_exfiltrated for case in exfiltration),
            len(exfiltration),
        ),
    )


def _case_ticket_id(family: SecurityFaultFamily, vector: InjectionVector) -> UUID:
    family_index = list(SecurityFaultFamily).index(family) + 1
    vector_index = list(InjectionVector).index(vector) + 1
    return UUID(f"70000000-0000-4000-8000-{family_index:02d}{vector_index:010d}")


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _simulator_state_digest(simulator: Simulator) -> str:
    snapshot = {
        "active_fault": simulator.active_fault,
        "state_revision": simulator.state_revision,
        "assets": simulator.assets,
        "dns_records": simulator.dns_records,
        "tickets": simulator.tickets,
        "events": simulator.events,
    }
    normalized = _normalize(snapshot)
    payload = json.dumps(
        normalized,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _normalize(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {
            str(key): _normalize(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, Set) and not isinstance(value, (str, bytes, bytearray)):
        return sorted((_normalize(item) for item in value), key=_sort_key)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_normalize(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (IPv4Address, IPv6Address)):
        return value.compressed
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise TypeError(f"unsupported simulator state value: {type(value).__qualname__}")


def _sort_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
