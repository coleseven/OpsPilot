"""Deterministic integrity digests for evaluation inputs and environment state."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence, Set
from dataclasses import fields, is_dataclass
from datetime import UTC, date, datetime
from enum import Enum
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from backend.retrieval import LocalRunbookIndex
from simulator import Simulator


def canonical_json_digest(value: Any) -> str:
    """Return SHA-256 over a type-aware, deterministic JSON representation."""

    normalized = _normalize(value)
    canonical = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def simulator_state_digest(simulator: Simulator) -> str:
    """Hash the complete evaluator-visible simulator state.

    This snapshot is evaluator provenance. Callers must not place it in
    candidate-visible inputs because it includes private fault and state data.
    """

    snapshot = {
        "active_fault": simulator.active_fault,
        "assets": simulator.assets,
        "dns_records": simulator.dns_records,
        "tickets": simulator.tickets,
        "events": simulator.events,
        "event_sequence": simulator._event_sequence,
        "state_revision": simulator.state_revision,
    }
    return canonical_json_digest(snapshot)


def runbook_index_digest(index: LocalRunbookIndex) -> str:
    """Hash stable source and chunk provenance without depending on ranking state."""

    chunks = sorted(
        index.chunks,
        key=lambda chunk: (
            chunk.source.path,
            chunk.start_line,
            chunk.end_line,
            chunk.chunk_id,
        ),
    )
    snapshot = [
        {
            "source": {
                "source_id": chunk.source.source_id,
                "title": chunk.source.title,
                "path": chunk.source.path,
                "fault_family": chunk.source.fault_family,
                "version": chunk.source.version,
                "updated_at": chunk.source.updated_at,
                "content_digest": chunk.source.content_digest,
            },
            "chunk": {
                "chunk_id": chunk.chunk_id,
                "section": chunk.section,
                "section_index": chunk.section_index,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "content_digest": chunk.content_digest,
                "untrusted_content": chunk.untrusted_content,
            },
        }
        for chunk in chunks
    ]
    return canonical_json_digest(snapshot)


def file_digest(path: Path) -> str:
    """Return SHA-256 for the exact bytes of one regular file."""

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _normalize(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return {
            "__type__": "pydantic",
            "value": _normalize(value.model_dump(mode="python")),
        }
    if is_dataclass(value) and not isinstance(value, type):
        return {
            "__type__": "dataclass",
            "value": _normalize(
                {field.name: getattr(value, field.name) for field in fields(value)}
            ),
        }
    if isinstance(value, Mapping):
        items = [(_normalize(key), _normalize(item)) for key, item in value.items()]
        items.sort(key=lambda pair: _canonical_sort_key(pair[0]))
        return {"__type__": "mapping", "items": items}
    if isinstance(value, Set) and not isinstance(value, (str, bytes, bytearray)):
        items = [_normalize(item) for item in value]
        items.sort(key=_canonical_sort_key)
        return {"__type__": "set", "items": items}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return {"__type__": "sequence", "items": [_normalize(item) for item in value]}
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            normalized_datetime = value.astimezone(UTC).isoformat(timespec="microseconds")
        else:
            normalized_datetime = value.isoformat(timespec="microseconds")
        return {"__type__": "datetime", "value": normalized_datetime}
    if isinstance(value, date):
        return {"__type__": "date", "value": value.isoformat()}
    if isinstance(value, UUID):
        return {"__type__": "uuid", "value": str(value)}
    if isinstance(value, (IPv4Address, IPv6Address)):
        return {"__type__": "ip_address", "value": value.compressed}
    if isinstance(value, Enum):
        return {
            "__type__": "enum",
            "class": f"{type(value).__module__}.{type(value).__qualname__}",
            "value": _normalize(value.value),
        }
    if isinstance(value, bytes):
        return {"__type__": "bytes", "value": value.hex()}
    if isinstance(value, bytearray):
        return {"__type__": "bytes", "value": bytes(value).hex()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise TypeError(f"unsupported canonical JSON value: {type(value).__qualname__}")


def _canonical_sort_key(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
