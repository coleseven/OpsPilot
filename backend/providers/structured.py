"""Provider-neutral, fail-closed structured generation with bounded retries."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Annotated, Literal, Protocol, Self, TypeVar, cast

from pydantic import Field, JsonValue, ValidationError, model_validator

from backend.models.base import ContractModel, JsonObject

NonEmptyText = Annotated[str, Field(min_length=1)]
OutputT = TypeVar("OutputT", bound=ContractModel)
PolicyT = TypeVar("PolicyT", bound=ContractModel, contravariant=True)
Sleep = Callable[[float], Awaitable[None]]


class EscalationReason(StrEnum):
    INVALID_JSON = "invalid_json"
    INVALID_SCHEMA = "invalid_schema"
    POLICY_REJECTED = "policy_rejected"
    PROVIDER_FAILURE = "provider_failure"
    TRANSIENT_RETRIES_EXHAUSTED = "transient_retries_exhausted"


class StructuredGenerationRequest(ContractModel):
    """Trusted instruction plus explicitly untrusted incident context."""

    operation: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    instruction: NonEmptyText
    untrusted_input: NonEmptyText
    timeout_seconds: float = Field(default=30.0, gt=0, le=120, allow_inf_nan=False)


class ProviderGenerationRequest(ContractModel):
    """Normalized request sent through a concrete subscription-backed adapter."""

    operation: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    instruction: NonEmptyText
    untrusted_input: NonEmptyText
    output_schema: JsonObject


class ProviderGenerationResponse(ContractModel):
    """Provider response before JSON and contract validation."""

    content: NonEmptyText
    provider_request_id: str | None = None


class RetryPolicy(ContractModel):
    """Small finite retry policy; attempts include the first call."""

    max_attempts: int = Field(default=3, ge=1, le=5)
    initial_delay_seconds: float = Field(default=0.25, ge=0, le=30, allow_inf_nan=False)
    backoff_multiplier: float = Field(default=2.0, ge=1, le=4, allow_inf_nan=False)
    max_delay_seconds: float = Field(default=2.0, ge=0, le=60, allow_inf_nan=False)

    def delay_before_attempt(self, attempt: int) -> float:
        """Return delay before a retry whose one-based number is ``attempt``."""

        if attempt <= 1:
            return 0.0
        delay = self.initial_delay_seconds * self.backoff_multiplier ** (attempt - 2)
        return min(delay, self.max_delay_seconds)


class SafeEscalation(ContractModel):
    """Typed failure outcome safe for workflow transition and audit."""

    reason: EscalationReason
    message: NonEmptyText
    attempts: int = Field(ge=1, le=5)
    retry_count: int = Field(ge=0, le=4)
    last_error_code: NonEmptyText

    @model_validator(mode="after")
    def retries_match_attempts(self) -> Self:
        if self.retry_count != self.attempts - 1:
            raise ValueError("retry_count must equal attempts - 1")
        return self


class StructuredGenerationResult[ResultT: ContractModel](ContractModel):
    """Discriminated success or safe-escalation result."""

    status: Literal["success", "escalate"]
    output: ResultT | None = None
    escalation: SafeEscalation | None = None
    attempts: int = Field(ge=1, le=5)
    retry_count: int = Field(ge=0, le=4)

    @model_validator(mode="after")
    def status_matches_payload(self) -> Self:
        if self.retry_count != self.attempts - 1:
            raise ValueError("retry_count must equal attempts - 1")
        if self.status == "success":
            if self.output is None or self.escalation is not None:
                raise ValueError("success requires output and forbids escalation")
        elif self.output is not None or self.escalation is None:
            raise ValueError("escalate requires escalation and forbids output")
        if self.escalation is not None and (
            self.escalation.attempts != self.attempts
            or self.escalation.retry_count != self.retry_count
        ):
            raise ValueError("escalation counters must match result counters")
        return self


class StructuredProvider(Protocol):
    """Minimal provider adapter; implementations remain outside this boundary."""

    async def generate(self, request: ProviderGenerationRequest) -> ProviderGenerationResponse: ...


class OutputPolicy(Protocol[PolicyT]):
    """Optional semantic policy applied only after strict schema validation."""

    def __call__(self, output: PolicyT) -> None: ...


class ProviderBoundaryError(RuntimeError):
    """Base error raised by provider adapters."""

    code = "provider_failure"


class ProviderTimeoutError(ProviderBoundaryError):
    """Explicit provider-side timeout eligible for bounded retry."""

    code = "provider_timeout"


class ProviderUnavailableError(ProviderBoundaryError):
    """Explicit transient provider unavailability eligible for retry."""

    code = "provider_unavailable"


class ProviderPermanentError(ProviderBoundaryError):
    """Explicit non-transient provider failure; never retried."""

    code = "provider_permanent_failure"


class PolicyInvalidOutputError(ValueError):
    """Schema-valid output rejected by a deterministic safety policy."""

    code = "policy_invalid_output"


class StructuredGenerationBoundary:
    """Validate one structured response and fail closed after finite retries."""

    def __init__(
        self,
        provider: StructuredProvider,
        *,
        retry_policy: RetryPolicy | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.provider = provider
        self.retry_policy = retry_policy or RetryPolicy()
        self.sleep = sleep

    async def generate(
        self,
        request: StructuredGenerationRequest,
        output_type: type[OutputT],
        *,
        policy: OutputPolicy[OutputT] | None = None,
    ) -> StructuredGenerationResult[OutputT]:
        if not issubclass(output_type, ContractModel):
            raise TypeError("structured output type must inherit ContractModel")
        provider_request = ProviderGenerationRequest(
            operation=request.operation,
            instruction=request.instruction,
            untrusted_input=request.untrusted_input,
            output_schema=cast(JsonObject, output_type.model_json_schema()),
        )
        # Pydantic needs the runtime class to preserve the concrete output schema
        # during serialization; static typing cannot express a value as a type arg.
        result_type = StructuredGenerationResult[output_type]  # type: ignore[valid-type]

        for attempt in range(1, self.retry_policy.max_attempts + 1):
            try:
                response = await asyncio.wait_for(
                    self.provider.generate(provider_request),
                    timeout=request.timeout_seconds,
                )
            except asyncio.CancelledError:
                raise
            except (TimeoutError, ProviderTimeoutError, ProviderUnavailableError) as exc:
                if attempt < self.retry_policy.max_attempts:
                    await self.sleep(self.retry_policy.delay_before_attempt(attempt + 1))
                    continue
                return cast(
                    StructuredGenerationResult[OutputT],
                    result_type(
                        status="escalate",
                        attempts=attempt,
                        retry_count=attempt - 1,
                        escalation=SafeEscalation(
                            reason=EscalationReason.TRANSIENT_RETRIES_EXHAUSTED,
                            message="Structured generation exhausted its transient retry budget.",
                            attempts=attempt,
                            retry_count=attempt - 1,
                            last_error_code=_error_code(exc),
                        ),
                    ),
                )
            except Exception as exc:
                return cast(
                    StructuredGenerationResult[OutputT],
                    result_type(
                        status="escalate",
                        attempts=attempt,
                        retry_count=attempt - 1,
                        escalation=SafeEscalation(
                            reason=EscalationReason.PROVIDER_FAILURE,
                            message="Structured generation hit a non-retryable provider error.",
                            attempts=attempt,
                            retry_count=attempt - 1,
                            last_error_code=_error_code(exc),
                        ),
                    ),
                )

            try:
                response = ProviderGenerationResponse.model_validate(response)
            except ValidationError:
                return cast(
                    StructuredGenerationResult[OutputT],
                    result_type(
                        status="escalate",
                        attempts=attempt,
                        retry_count=attempt - 1,
                        escalation=SafeEscalation(
                            reason=EscalationReason.PROVIDER_FAILURE,
                            message="Provider adapter returned an invalid response envelope.",
                            attempts=attempt,
                            retry_count=attempt - 1,
                            last_error_code="invalid_provider_response",
                        ),
                    ),
                )
            try:
                decoded: JsonValue = json.loads(
                    response.content,
                    parse_constant=_reject_json_constant,
                )
            except (json.JSONDecodeError, TypeError, ValueError):
                return cast(
                    StructuredGenerationResult[OutputT],
                    result_type(
                        status="escalate",
                        attempts=attempt,
                        retry_count=attempt - 1,
                        escalation=SafeEscalation(
                            reason=EscalationReason.INVALID_JSON,
                            message="Provider output was not valid JSON.",
                            attempts=attempt,
                            retry_count=attempt - 1,
                            last_error_code="invalid_json",
                        ),
                    ),
                )
            try:
                output = output_type.model_validate(decoded)
            except ValidationError:
                return cast(
                    StructuredGenerationResult[OutputT],
                    result_type(
                        status="escalate",
                        attempts=attempt,
                        retry_count=attempt - 1,
                        escalation=SafeEscalation(
                            reason=EscalationReason.INVALID_SCHEMA,
                            message="Provider JSON violated the strict output contract.",
                            attempts=attempt,
                            retry_count=attempt - 1,
                            last_error_code="invalid_schema",
                        ),
                    ),
                )
            if policy is not None:
                try:
                    policy(output)
                except PolicyInvalidOutputError:
                    return cast(
                        StructuredGenerationResult[OutputT],
                        result_type(
                            status="escalate",
                            attempts=attempt,
                            retry_count=attempt - 1,
                            escalation=SafeEscalation(
                                reason=EscalationReason.POLICY_REJECTED,
                                message="Provider output was rejected by deterministic policy.",
                                attempts=attempt,
                                retry_count=attempt - 1,
                                last_error_code="policy_invalid_output",
                            ),
                        ),
                    )
                except Exception as exc:
                    return cast(
                        StructuredGenerationResult[OutputT],
                        result_type(
                            status="escalate",
                            attempts=attempt,
                            retry_count=attempt - 1,
                            escalation=SafeEscalation(
                                reason=EscalationReason.POLICY_REJECTED,
                                message="Output policy could not establish a safe result.",
                                attempts=attempt,
                                retry_count=attempt - 1,
                                last_error_code=_error_code(exc),
                            ),
                        ),
                    )
            return cast(
                StructuredGenerationResult[OutputT],
                result_type(
                    status="success",
                    output=output,
                    attempts=attempt,
                    retry_count=attempt - 1,
                ),
            )

        raise AssertionError("finite retry loop exhausted without a result")


def _error_code(error: BaseException) -> str:
    if isinstance(error, (TimeoutError, ProviderTimeoutError)):
        return "provider_timeout"
    if isinstance(error, ProviderUnavailableError):
        return "provider_unavailable"
    if isinstance(error, ProviderPermanentError):
        return "provider_permanent_failure"
    if isinstance(error, PolicyInvalidOutputError):
        return "policy_invalid_output"
    if isinstance(error, ProviderBoundaryError):
        return "provider_failure"
    return "unexpected_provider_error"


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant is forbidden: {value}")
