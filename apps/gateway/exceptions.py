"""
Exception hierarchy for the gateway module.

Defines all exceptions that can be raised during LLM provider operations,
with specific exception types for different failure modes.
"""

from typing import Optional


class ProviderError(Exception):
    """Base exception for all provider-related errors."""

    pass


class ProviderRateLimitError(ProviderError):
    """
    Raised when the LLM provider returns a rate limit error.

    Attributes:
        retry_after: Recommended number of seconds to wait before retrying.
                     Extracted from the provider's response headers.
    """

    def __init__(self, message: str, retry_after: Optional[int] = None):
        """
        Initialize the rate limit error.

        Args:
            message: Human-readable error message.
            retry_after: Recommended retry delay in seconds (optional).
        """
        super().__init__(message)
        self.retry_after = retry_after or 60


class ProviderServerError(ProviderError):
    """
    Raised when the LLM provider returns a 5xx server error.

    These errors are transient and retryable.
    """

    pass


class ProviderTimeoutError(ProviderError):
    """
    Raised when the LLM provider request times out.

    This can occur during connection or response streaming.
    These errors are transient and retryable.
    """

    pass


class ProviderAuthError(ProviderError):
    """
    Raised when authentication to the LLM provider fails.

    This indicates an invalid API key or credentials and is NOT retryable.
    The configuration must be fixed before continuing.
    """

    pass


class ProviderBadRequestError(ProviderError):
    """
    Raised when the request is malformed (4xx client error).

    This is NOT retryable; the request must be corrected before retrying.
    Common causes: invalid parameters, unsupported model, schema violations.
    """

    pass


class CacheError(Exception):
    """
    Raised when the semantic cache encounters an error.

    Cache errors should not block the main flow; the system falls back to
    making a real LLM call if caching fails.
    """

    pass


class FallbackError(ProviderError):
    """
    Raised when the entire fallback chain is exhausted and no response could be generated.

    This should rarely happen since the final fallback is a degraded response.
    """

    pass
