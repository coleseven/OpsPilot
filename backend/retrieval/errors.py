"""Typed failures for deterministic local runbook retrieval."""

from __future__ import annotations


class RetrievalError(RuntimeError):
    """Base class for retrieval failures."""


class RunbookPathError(RetrievalError):
    """A requested or discovered path escapes the configured corpus root."""


class MalformedRunbookError(RetrievalError):
    """A runbook does not satisfy the strict Markdown metadata contract."""


class DuplicateRunbookIdError(RetrievalError):
    """Two corpus documents declare the same runbook identifier."""


class InvalidRetrievalQueryError(RetrievalError):
    """A search query is empty or contains no searchable terms."""


class InvalidTopKError(RetrievalError):
    """A requested result count is outside the supported bounds."""
