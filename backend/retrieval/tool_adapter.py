"""Adapter from the local retrieval index to the tool gateway contract."""

from __future__ import annotations

from typing import Any

from .index import LocalRunbookIndex


class LocalRunbookToolSearch:
    """Expose cited local retrieval through ``Simulator.search_runbooks`` injection."""

    def __init__(self, index: LocalRunbookIndex) -> None:
        self.index = index

    def __call__(self, *, query: str, limit: int) -> dict[str, Any]:
        result = self.index.search(query, top_k=limit)
        return {
            "matches": [
                {
                    "runbook_id": hit.chunk.source.source_id,
                    "title": hit.chunk.source.title,
                    "excerpt": hit.chunk.content,
                    "score": hit.score,
                    "citation": hit.citation,
                    "content_digest": hit.content_digest,
                    "untrusted_content": hit.untrusted_content,
                }
                for hit in result.hits
            ],
            "error": None,
        }
