"""
Fallback chain for graceful degradation.

Executes LLM providers in order with multiple fallback levels.
Guaranteed to return a response (never raises) by always having a degraded response fallback.
"""

import logging
from typing import Optional

from apps.gateway.cache import SemanticCache
from apps.gateway.exceptions import (
    ProviderError,
    ProviderAuthError,
    ProviderBadRequestError,
)
from apps.gateway.providers.base import (
    AbstractLLMProvider,
    LLMConfig,
    LLMResponse,
    Message,
    TokenUsage,
)
from apps.gateway.retry import RetryEngine

logger = logging.getLogger(__name__)


class FallbackChain:
    """
    Multi-level fallback chain for LLM calls.

    Executes in this order:
        1. Primary provider (OpenAI) with retry engine (up to 3 attempts)
        2. Secondary provider (Anthropic) with no retries (fail fast)
        3. Stale cache lookup (any cached response if both providers fail)
        4. Degraded response (always succeeds, never raises)

    The fourth fallback guarantees the system never returns a 500 error.

    Args:
        primary: Primary LLM provider (usually OpenAI).
        secondary: Secondary LLM provider (usually Anthropic).
        cache: Semantic cache instance.
        retry_engine: Retry engine for transient failures.

    Example:
        chain = FallbackChain(openai_provider, anthropic_provider, cache, retry_engine)
        response = chain.execute(messages, config)  # Never raises
    """

    # Default degraded response when everything fails
    DEGRADED_RESPONSE = (
        "I apologize, but I'm currently experiencing service difficulties and cannot "
        "process your request at this moment. Please try again in a few moments. "
        "The service is temporarily unavailable; please retry shortly."
    )

    def __init__(
        self,
        primary: AbstractLLMProvider,
        secondary: AbstractLLMProvider,
        cache: SemanticCache,
        retry_engine: RetryEngine,
    ):
        """Initialize the fallback chain."""
        self.primary = primary
        self.secondary = secondary
        self.cache = cache
        self.retry_engine = retry_engine

    def execute(self, messages: list[Message], config: LLMConfig) -> LLMResponse:
        """
        Execute the fallback chain.

        Args:
            messages: Conversation messages.
            config: LLM configuration.

        Returns:
            LLMResponse (never raises). Response includes provider field to indicate source.

        Note:
            The provider field is set to:
            - "openai": Primary provider succeeded
            - "anthropic": Secondary provider succeeded
            - "cache": Stale cache was used
            - "degraded": All providers failed, using default degraded response
        """
        # Try primary (OpenAI with retries)
        logger.info("Fallback chain: attempting primary provider (OpenAI)")
        try:
            response = self.retry_engine.execute(
                lambda: self.primary.complete(messages, config)
            )
            logger.info("Fallback chain: primary provider succeeded")
            return response

        except ProviderAuthError:
            # Don't fall through on auth errors; they indicate bad configuration
            logger.error("Fallback chain: primary auth error (non-retryable)")
            return self._degraded_response()

        except ProviderBadRequestError:
            # Don't fall through on bad request errors
            logger.error("Fallback chain: primary bad request (non-retryable)")
            return self._degraded_response()

        except ProviderError as e:
            logger.warning("Fallback chain: primary provider failed after retries: %s", str(e))

        # Try secondary (Anthropic, no retries)
        logger.info("Fallback chain: attempting secondary provider (Anthropic)")
        try:
            response = self.secondary.complete(messages, config)
            logger.info("Fallback chain: secondary provider succeeded")
            return response

        except ProviderAuthError:
            logger.error("Fallback chain: secondary auth error")

        except ProviderBadRequestError:
            logger.error("Fallback chain: secondary bad request")

        except ProviderError as e:
            logger.warning("Fallback chain: secondary provider failed: %s", str(e))

        # Try stale cache (return any cached response, even if expired)
        logger.info("Fallback chain: checking for stale cache entries")
        stale_response = self._get_stale_cache(messages)
        if stale_response:
            logger.info("Fallback chain: returning stale cache response")
            return stale_response

        # All else failed; return degraded response
        logger.warning("Fallback chain: all providers failed and no cache available. Returning degraded response.")
        return self._degraded_response()

    def _get_stale_cache(self, messages: list[Message]) -> Optional[LLMResponse]:
        """
        Attempt to retrieve any cached response (even if semantically dissimilar).

        This is a last-resort fallback. Returns the first cached response found.

        Args:
            messages: Conversation messages (used to search cache).

        Returns:
            A cached LLMResponse if any exists, else None.
        """
        try:
            # Get the first user message as a search query
            for msg in messages:
                if msg.role_value == "user":
                    cached = self.cache.get(msg.content)
                    if cached:
                        return cached
            return None

        except Exception as e:
            logger.warning("Failed to retrieve stale cache: %s", str(e))
            return None

    def _degraded_response(self) -> LLMResponse:
        """
        Generate a degraded response (always succeeds, never raises).

        Returns:
            LLMResponse with status=degraded and a polite error message.
        """
        return LLMResponse(
            content=self.DEGRADED_RESPONSE,
            usage=TokenUsage(input_tokens=0, output_tokens=0),
            model="unknown",
            provider="degraded",
            tool_calls=[],
            finish_reason="degraded",
        )
