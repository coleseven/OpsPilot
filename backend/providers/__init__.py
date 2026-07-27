"""Provider-neutral structured-generation boundary."""

from .advisory import AdvisoryBusyError, WorkflowAdvisory, WorkflowAdvisoryService
from .ollama import OllamaProviderConfig, OllamaStructuredProvider, OllamaTransport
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
    "AdvisoryBusyError",
    "EscalationReason",
    "OllamaProviderConfig",
    "OllamaStructuredProvider",
    "OllamaTransport",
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
    "WorkflowAdvisory",
    "WorkflowAdvisoryService",
]
