"""Strict contracts for deterministic, citation-backed runbook retrieval.

Retrieved prose is always represented as untrusted data. These models carry no
instruction or executable fields, and the marker cannot be set to ``False``.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from .base import ContractModel

NonEmptyId = Annotated[str, Field(min_length=1, max_length=200)]
NonEmptyText = Annotated[str, Field(min_length=1)]
Sha256Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
StableId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")]
SemanticVersion = Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")]


def content_digest(content: str) -> str:
    """Return the lowercase SHA-256 digest used by chunks and hits."""

    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def stable_citation(
    source_id: str,
    chunk_id: str,
    start_line: int,
    end_line: int,
) -> str:
    """Build a deterministic citation independent of search rank."""

    return f"runbook://{source_id}/{chunk_id}#L{start_line}-L{end_line}"


class SourceDocumentMetadata(ContractModel):
    """Identity and provenance for one indexed runbook source."""

    model_config = ConfigDict(frozen=True)

    source_id: StableId
    title: NonEmptyText
    path: NonEmptyText
    fault_family: StableId
    version: SemanticVersion
    updated_at: date
    content_digest: Sha256Digest

    @field_validator("path")
    @classmethod
    def path_is_safe_and_relative(cls, value: str) -> str:
        if "\\" in value:
            raise ValueError("path must use POSIX separators")
        path = PurePosixPath(value)
        if path.is_absolute() or ":" in value:
            raise ValueError("path must be relative")
        if any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError("path cannot contain empty or traversal segments")
        return value


class RunbookChunk(ContractModel):
    """Immutable indexed runbook text with source and line provenance."""

    model_config = ConfigDict(frozen=True)

    chunk_id: StableId
    source: SourceDocumentMetadata
    section: NonEmptyText
    section_index: int = Field(ge=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    content: NonEmptyText
    content_digest: Sha256Digest
    untrusted_content: Literal[True] = True

    @model_validator(mode="after")
    def positions_and_digest_are_consistent(self) -> Self:
        if self.end_line < self.start_line:
            raise ValueError("end_line cannot precede start_line")
        if self.content_digest != content_digest(self.content):
            raise ValueError("content_digest does not match content")
        return self


class RunbookSearchRequest(ContractModel):
    """Bounded deterministic runbook query."""

    model_config = ConfigDict(frozen=True)

    query: NonEmptyText
    top_k: int = Field(default=5, ge=1, le=20)


class RetrievalHit(ContractModel):
    """One ranked chunk with a caller-verifiable stable citation."""

    model_config = ConfigDict(frozen=True)

    citation: NonEmptyId
    score: float = Field(ge=0.0, le=1.0)
    chunk: RunbookChunk
    content_digest: Sha256Digest
    untrusted_content: Literal[True] = True

    @model_validator(mode="after")
    def citation_and_digest_match_chunk(self) -> Self:
        expected = stable_citation(
            self.chunk.source.source_id,
            self.chunk.chunk_id,
            self.chunk.start_line,
            self.chunk.end_line,
        )
        if self.citation != expected:
            raise ValueError("citation does not match chunk provenance")
        if self.content_digest != self.chunk.content_digest:
            raise ValueError("content_digest does not match chunk")
        return self


class RetrievalResult(ContractModel):
    """Search response tied to its exact request and unique evidence citations."""

    model_config = ConfigDict(frozen=True)

    request: RunbookSearchRequest
    query: NonEmptyText
    hits: list[RetrievalHit] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def request_and_hits_are_consistent(self) -> Self:
        if self.query != self.request.query:
            raise ValueError("result query does not match request query")
        if len(self.hits) > self.request.top_k:
            raise ValueError("hit count exceeds requested top_k")
        citations = [hit.citation for hit in self.hits]
        if len(citations) != len(set(citations)):
            raise ValueError("duplicate hit citations are not allowed")
        return self
