"""
Retry engine with exponential backoff for LLM provider calls.

Automatically retries transient failures with exponential delay,
jitter, and special handling for rate limit errors.
"""

import logging
import random
import time
from typing import Callable, TypeVar

from apps.gateway.exceptions import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderServerError,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


class RetryEngine:
    """
    Retries a provider call with exponential backoff and jitter.

    Configuration:
        max_attempts: Maximum number of attempts (default: 3).
        base_delay: Base delay in seconds between retries (default: 1.0).
        max_delay: Maximum delay cap in seconds (default: 60.0).
        jitter: Whether to add random jitter (default: True).

    Retryable errors:
        - ProviderRateLimitError: Uses retry_after header if available
        - ProviderServerError: Always retried
        - ProviderTimeoutError: Always retried

    Non-retryable errors (raised immediately):
        - ProviderAuthError: Invalid credentials
        - ProviderBadRequestError: Malformed request
        - Other exceptions: Re-raised as-is

    Example:
        engine = RetryEngine(max_attempts=3)
        result = engine.execute(
            lambda: provider.complete(messages, config)
        )
    """

    def __init__(
        self,
        max_attempts: int = 3,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        jitter: bool = True,
    ):
        """
        Initialize the retry engine.

        Args:
            max_attempts: Maximum number of retry attempts.
            base_delay: Initial delay between retries in seconds.
            max_delay: Maximum cap on delay.
            jitter: Whether to add ±25% random jitter to delays.
        """
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.jitter = jitter

    def execute(self, fn: Callable[[], T]) -> T:
        """
        Execute a function with automatic retry logic.

        Args:
            fn: Callable that performs the operation. Should raise ProviderError on failure.

        Returns:
            The function's return value on success.

        Raises:
            ProviderError: If all retries are exhausted or if a non-retryable error occurs.
        """
        last_exception: ProviderError | None = None

        for attempt in range(1, self.max_attempts + 1):
            try:
                logger.debug("Attempt %d/%d", attempt, self.max_attempts)
                return fn()

            except ProviderRateLimitError as e:
                last_exception = e
                if attempt == self.max_attempts:
                    logger.error(
                        "Rate limit hit on final attempt. Raising ProviderRateLimitError"
                    )
                    raise

                # Use retry_after header if available, otherwise use exponential backoff
                delay = e.retry_after if e.retry_after else self._calculate_delay(attempt)
                logger.warning(
                    "Rate limited on attempt %d/%d. Retrying in %d seconds",
                    attempt,
                    self.max_attempts,
                    delay,
                )
                time.sleep(delay)

            except (ProviderServerError, ProviderTimeoutError) as e:
                last_exception = e
                if attempt == self.max_attempts:
                    logger.error(
                        "Transient error on final attempt: %s. Raising %s",
                        str(e),
                        type(e).__name__,
                    )
                    raise

                delay = self._calculate_delay(attempt)
                logger.warning(
                    "%s on attempt %d/%d. Retrying in %d seconds",
                    type(e).__name__,
                    attempt,
                    self.max_attempts,
                    delay,
                )
                time.sleep(delay)

            except ProviderError as e:
                # Non-retryable provider errors (auth, bad request, etc.)
                logger.error("Non-retryable provider error: %s", str(e))
                raise

            except Exception as e:
                # Unexpected errors are not retried
                logger.error("Unexpected error (not retrying): %s", str(e))
                raise

        # This should never be reached, but for safety
        if last_exception:
            raise last_exception
        raise RuntimeError("RetryEngine exhausted without exception")

    def _calculate_delay(self, attempt: int) -> float:
        """
        Calculate delay for exponential backoff with optional jitter.

        Formula: base_delay * (2 ^ (attempt - 1)) with optional jitter.

        Args:
            attempt: Current attempt number (1-indexed).

        Returns:
            Delay in seconds, capped at max_delay.
        """
        # Exponential backoff: 1s, 2s, 4s, 8s, ...
        delay = self.base_delay * (2 ** (attempt - 1))

        # Cap at max_delay
        delay = min(delay, self.max_delay)

        # Add jitter (±25%)
        if self.jitter:
            jitter_factor = random.uniform(0.75, 1.25)
            delay = delay * jitter_factor

        return delay
