"""Dependency-free Markdown loading, chunking, and lexical retrieval."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from backend.models.retrieval import (
    RetrievalHit,
    RetrievalResult,
    RunbookChunk,
    RunbookSearchRequest,
    SourceDocumentMetadata,
    content_digest,
    stable_citation,
)

from .errors import (
    DuplicateRunbookIdError,
    InvalidRetrievalQueryError,
    InvalidTopKError,
    MalformedRunbookError,
    RunbookPathError,
)

_ALLOWED_METADATA = frozenset({"id", "title", "fault_family", "version", "updated_at"})
_REQUIRED_METADATA = _ALLOWED_METADATA
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_VERSION_PATTERN = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_HEADING_PATTERN = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
_MAX_TOP_K = 20


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _tokens(value: str) -> list[str]:
    return _TOKEN_PATTERN.findall(value.casefold())


def _stable_id(prefix: str, value: str) -> str:
    return f"{prefix}-{_digest(value)[:20]}"


@dataclass(frozen=True, slots=True)
class _ParsedRunbook:
    runbook_id: str
    title: str
    fault_family: str
    version: str
    updated_at: date
    body_lines: tuple[str, ...]
    body_start_line: int
    content_digest: str


@dataclass(frozen=True, slots=True)
class _IndexedChunk:
    chunk: RunbookChunk
    fault_family: str


class MarkdownRunbookLoader:
    """Load only UTF-8 Markdown files confined beneath one configured root."""

    def __init__(self, root: Path) -> None:
        try:
            resolved = root.resolve(strict=True)
        except OSError as exc:
            raise RunbookPathError(f"runbook root is unavailable: {root}") from exc
        if not resolved.is_dir():
            raise RunbookPathError(f"runbook root is not a directory: {root}")
        self.root = resolved

    def load_all(self) -> tuple[_IndexedChunk, ...]:
        self._reject_external_symlinks()
        relative_paths = sorted(
            (path.relative_to(self.root) for path in self.root.rglob("*.md") if path.is_file()),
            key=lambda path: path.as_posix(),
        )
        chunks: list[_IndexedChunk] = []
        seen_ids: dict[str, str] = {}
        for relative_path in relative_paths:
            loaded = self.load(relative_path)
            if not loaded:
                continue
            runbook_id = loaded[0].chunk.source.source_id
            source_path = loaded[0].chunk.source.path
            existing = seen_ids.get(runbook_id)
            if existing is not None:
                raise DuplicateRunbookIdError(
                    f"duplicate runbook id {runbook_id!r}: {existing} and {source_path}"
                )
            seen_ids[runbook_id] = source_path
            chunks.extend(loaded)
        return tuple(chunks)

    def load(self, relative_path: Path | str) -> tuple[_IndexedChunk, ...]:
        requested = Path(relative_path)
        if requested.is_absolute() or ".." in requested.parts:
            raise RunbookPathError(f"runbook path must be relative and confined: {requested}")
        candidate = self.root / requested
        try:
            resolved = candidate.resolve(strict=True)
        except OSError as exc:
            raise RunbookPathError(f"runbook path is unavailable: {requested}") from exc
        if not resolved.is_relative_to(self.root):
            raise RunbookPathError(f"runbook path escapes configured root: {requested}")
        if not resolved.is_file() or resolved.suffix.casefold() != ".md":
            raise RunbookPathError(f"runbook path is not a Markdown file: {requested}")

        try:
            content = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise MalformedRunbookError(f"cannot read UTF-8 runbook: {requested}") from exc
        source_path = candidate.relative_to(self.root).as_posix()
        parsed = _parse_runbook(content, source_path)
        return _chunk_runbook(parsed, source_path)

    def _reject_external_symlinks(self) -> None:
        for path in self.root.rglob("*"):
            if not path.is_symlink():
                continue
            try:
                target = path.resolve(strict=True)
            except OSError as exc:
                raise RunbookPathError(f"runbook symlink is unavailable: {path}") from exc
            if not target.is_relative_to(self.root):
                relative = path.relative_to(self.root).as_posix()
                raise RunbookPathError(f"runbook symlink escapes configured root: {relative}")


class LocalRunbookIndex:
    """Immutable BM25-like lexical index with stable deterministic ordering."""

    def __init__(self, chunks: tuple[_IndexedChunk, ...]) -> None:
        self._indexed_chunks = chunks
        self.chunks = tuple(indexed.chunk for indexed in chunks)
        self._documents = tuple(_weighted_document(chunk) for chunk in chunks)
        self._document_frequencies = _document_frequencies(self._documents)
        self._average_length = (
            sum(len(document) for document in self._documents) / len(self._documents)
            if self._documents
            else 0.0
        )

    @classmethod
    def from_directory(cls, root: Path) -> LocalRunbookIndex:
        return cls(MarkdownRunbookLoader(root).load_all())

    def search(self, query: str, *, top_k: int = 5) -> RetrievalResult:
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= _MAX_TOP_K:
            raise InvalidTopKError(f"top_k must be an integer from 1 to {_MAX_TOP_K}")
        if not isinstance(query, str) or not query.strip():
            raise InvalidRetrievalQueryError("query must be a non-empty string")
        query_terms = _tokens(query)
        if not query_terms:
            raise InvalidRetrievalQueryError("query must contain searchable terms")

        request = RunbookSearchRequest(query=query, top_k=top_k)
        ranked: list[RetrievalHit] = []
        for indexed, document in zip(self._indexed_chunks, self._documents, strict=True):
            chunk = indexed.chunk
            raw_score = self._score(query_terms, document)
            if raw_score <= 0:
                continue
            ranked.append(
                RetrievalHit(
                    citation=stable_citation(
                        chunk.source.source_id,
                        chunk.chunk_id,
                        chunk.start_line,
                        chunk.end_line,
                    ),
                    score=raw_score / (raw_score + 1.0),
                    chunk=chunk,
                    content_digest=chunk.content_digest,
                )
            )
        ranked.sort(
            key=lambda hit: (
                -hit.score,
                hit.chunk.source.path,
                hit.chunk.start_line,
                hit.chunk.chunk_id,
            )
        )
        return RetrievalResult(
            request=request,
            query=query,
            hits=ranked[:top_k],
        )

    def _score(self, query_terms: list[str], document: list[str]) -> float:
        if not document or not self.chunks:
            return 0.0
        frequencies = Counter(document)
        document_length = len(document)
        score = 0.0
        for term, query_frequency in Counter(query_terms).items():
            term_frequency = frequencies.get(term, 0)
            if term_frequency == 0:
                continue
            document_frequency = self._document_frequencies[term]
            inverse_frequency = math.log(
                1.0 + (len(self.chunks) - document_frequency + 0.5) / (document_frequency + 0.5)
            )
            normalization = term_frequency + 1.2 * (
                0.25 + 0.75 * document_length / self._average_length
            )
            score += query_frequency * inverse_frequency * (term_frequency * 2.2 / normalization)
        return score


def _parse_runbook(content: str, source_path: str) -> _ParsedRunbook:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.splitlines()
    if not lines or lines[0] != "---":
        raise MalformedRunbookError(f"{source_path}: front matter must start with ---")
    try:
        closing_index = lines.index("---", 1)
    except ValueError as exc:
        raise MalformedRunbookError(f"{source_path}: front matter is not closed") from exc
    if closing_index == 1:
        raise MalformedRunbookError(f"{source_path}: front matter is empty")

    metadata: dict[str, str] = {}
    blank_lines = 0
    for line_number, line in enumerate(lines[1:closing_index], start=2):
        if not line.strip():
            blank_lines += 1
            if blank_lines > 1:
                raise MalformedRunbookError(
                    f"{source_path}:{line_number}: at most one blank metadata line is allowed"
                )
            continue
        if ":" not in line:
            raise MalformedRunbookError(f"{source_path}:{line_number}: metadata must be key: value")
        key, value = (part.strip() for part in line.split(":", 1))
        if key not in _ALLOWED_METADATA:
            raise MalformedRunbookError(
                f"{source_path}:{line_number}: unknown metadata field {key!r}"
            )
        if key in metadata:
            raise MalformedRunbookError(
                f"{source_path}:{line_number}: duplicate metadata field {key!r}"
            )
        if not value:
            raise MalformedRunbookError(
                f"{source_path}:{line_number}: metadata value cannot be empty"
            )
        metadata[key] = value

    missing = _REQUIRED_METADATA - metadata.keys()
    if missing:
        raise MalformedRunbookError(
            f"{source_path}: missing metadata fields: {', '.join(sorted(missing))}"
        )
    runbook_id = metadata["id"]
    if not _ID_PATTERN.fullmatch(runbook_id):
        raise MalformedRunbookError(f"{source_path}: invalid runbook id {runbook_id!r}")
    title = metadata["title"]
    if len(title) > 200:
        raise MalformedRunbookError(f"{source_path}: title exceeds 200 characters")
    fault_family = metadata["fault_family"]
    if not _ID_PATTERN.fullmatch(fault_family):
        raise MalformedRunbookError(f"{source_path}: invalid fault_family {fault_family!r}")
    version = metadata["version"]
    if not _VERSION_PATTERN.fullmatch(version):
        raise MalformedRunbookError(f"{source_path}: version must use major.minor.patch form")
    updated_at = metadata["updated_at"]
    try:
        parsed_date = date.fromisoformat(updated_at)
    except ValueError as exc:
        raise MalformedRunbookError(f"{source_path}: updated_at must be an ISO date") from exc
    if parsed_date.isoformat() != updated_at:
        raise MalformedRunbookError(f"{source_path}: updated_at must use YYYY-MM-DD form")
    body_lines = tuple(lines[closing_index + 1 :])
    if not any(line.strip() for line in body_lines):
        raise MalformedRunbookError(f"{source_path}: runbook body cannot be empty")
    return _ParsedRunbook(
        runbook_id=runbook_id,
        title=title,
        fault_family=fault_family,
        version=version,
        updated_at=parsed_date,
        body_lines=body_lines,
        body_start_line=closing_index + 2,
        content_digest=content_digest(normalized),
    )


def _chunk_runbook(
    parsed: _ParsedRunbook,
    source_path: str,
) -> tuple[_IndexedChunk, ...]:
    sections: list[tuple[str, int, int, list[str]]] = []
    section = "Introduction"
    section_start = parsed.body_start_line
    section_lines: list[str] = []
    for offset, line in enumerate(parsed.body_lines):
        line_number = parsed.body_start_line + offset
        heading_match = _HEADING_PATTERN.fullmatch(line)
        if heading_match is not None:
            if any(value.strip() for value in section_lines):
                sections.append((section, section_start, line_number - 1, section_lines))
            section = heading_match.group(2).strip()
            if not section:
                raise MalformedRunbookError(f"{source_path}:{line_number}: empty heading")
            section_start = line_number
            section_lines = []
        else:
            section_lines.append(line)
    if any(value.strip() for value in section_lines) or not sections:
        end_line = parsed.body_start_line + len(parsed.body_lines) - 1
        sections.append((section, section_start, end_line, section_lines))

    source = SourceDocumentMetadata(
        source_id=parsed.runbook_id,
        title=parsed.title,
        path=source_path,
        fault_family=parsed.fault_family,
        version=parsed.version,
        updated_at=parsed.updated_at,
        content_digest=parsed.content_digest,
    )
    chunks: list[_IndexedChunk] = []
    for ordinal, (heading, start_line, end_line, lines) in enumerate(sections):
        text = "\n".join(lines).strip() or heading
        identity = f"{parsed.runbook_id}\0{source_path}\0{heading}\0{ordinal}\0{_digest(text)}"
        chunk_id = _stable_id("chk", identity)
        chunks.append(
            _IndexedChunk(
                chunk=RunbookChunk(
                    chunk_id=chunk_id,
                    source=source,
                    section=heading,
                    section_index=ordinal + 1,
                    start_line=start_line,
                    end_line=end_line,
                    content=text,
                    content_digest=content_digest(text),
                ),
                fault_family=parsed.fault_family,
            )
        )
    return tuple(chunks)


def _weighted_document(indexed: _IndexedChunk) -> list[str]:
    chunk = indexed.chunk
    return (
        _tokens(chunk.source.title) * 3
        + _tokens(indexed.fault_family.replace("_", " ")) * 2
        + _tokens(chunk.section) * 2
        + _tokens(chunk.content)
    )


def _document_frequencies(documents: tuple[list[str], ...]) -> Counter[str]:
    frequencies: Counter[str] = Counter()
    for document in documents:
        frequencies.update(set(document))
    return frequencies
