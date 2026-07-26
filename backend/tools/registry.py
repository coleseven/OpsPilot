"""Tool metadata registry and role-based allowlist."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from pydantic import BaseModel

from backend.models import AgentRole, ApprovalLevel, RiskLevel

from .exceptions import ToolNotFoundError


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Immutable registration metadata for one callable tool."""

    name: str
    purpose: str
    allowed_roles: frozenset[AgentRole]
    state_changing: bool
    risk_level: RiskLevel
    required_approval: ApprovalLevel
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    possible_errors: tuple[str, ...]
    simulator_method: str
    audit_required: bool = True

    def __post_init__(self) -> None:
        if not self.name or not self.name.isidentifier():
            raise ValueError(f"invalid tool name: {self.name!r}")
        if not self.allowed_roles:
            raise ValueError(f"{self.name} must allow at least one agent role")
        if not self.audit_required:
            raise ValueError("OpsPilot Phase 1 requires every tool call to be audited")
        if self.state_changing and self.required_approval is ApprovalLevel.NONE:
            raise ValueError(f"state-changing tool {self.name} must require approval")
        if not self.state_changing and self.required_approval is not ApprovalLevel.NONE:
            raise ValueError(f"read-only tool {self.name} cannot require write approval")


class ToolRegistry:
    """Fail-closed registry used as the sole tool discovery source."""

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._specs:
            raise ValueError(f"tool {spec.name!r} is already registered")
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        try:
            return self._specs[name]
        except KeyError as exc:
            raise ToolNotFoundError(f"tool {name!r} is not registered") from exc

    def allowed_for(self, role: AgentRole) -> tuple[ToolSpec, ...]:
        return tuple(spec for spec in self._specs.values() if role in spec.allowed_roles)

    def snapshot(self) -> Mapping[str, ToolSpec]:
        return MappingProxyType(dict(self._specs))
