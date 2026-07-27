"""Provider-neutral structured-generation boundary."""

from .structured import (
    EscalationReason,
    OutputPolicy,
    PolicyInvalidOutputError,
    ProviderBoundaryError,
    ProviderGenerationRequest,
    ProviderGenerationResponse,
    ProviderPermanentError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RetryPolicy,
    SafeEscalation,
    StructuredGenerationBoundary,
    StructuredGenerationRequest,
    StructuredGenerationResult,
    StructuredProvider,
)

__all__ = [
    "EscalationReason",
    "OutputPolicy",
    "PolicyInvalidOutputError",
    "ProviderBoundaryError",
    "ProviderGenerationRequest",
    "ProviderGenerationResponse",
    "ProviderPermanentError",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "RetryPolicy",
    "SafeEscalation",
    "StructuredGenerationBoundary",
    "StructuredGenerationRequest",
    "StructuredGenerationResult",
    "StructuredProvider",
]
