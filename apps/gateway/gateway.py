"""
LLM Gateway — unified interface for all LLM operations.

The only public entry point for other modules to interact with LLM providers.
Handles caching, fallback chains, and provider abstraction transparently.
"""

import logging
from typing import AsyncIterator, Optional

import redis
from django.conf import settings
from openai import OpenAI

from apps.gateway.cache import SemanticCache
from apps.gateway.exceptions import ProviderError
from apps.gateway.fallback import FallbackChain
from apps.gateway.providers.base import (
    LLMConfig,
    LLMResponse,
    Message,
)
from apps.gateway.providers.openai import OpenAIProvider
from apps.gateway.providers.anthropic import AnthropicProvider
from apps.gateway.retry import RetryEngine

logger = logging.getLogger(__name__)


class LLMGateway:
    """
    Unified interface for all LLM provider operations.

    This is the ONLY class that other modules should import from `apps.gateway`.
    It abstracts away provider selection, caching, retries, and fallBack handling.

    Configuration (from Django settings):
        OPENAI_API_KEY: OpenAI API key
        ANTHROPIC_API_KEY: Anthropic API key
        LLM_DEFAULT_MODEL: Default model (default: 'gpt-4o-mini')
        LLM_TIMEOUT: Request timeout in seconds (default: 30)
        LLM_MAX_RETRIES: Max retry attempts (default: 3)
        SEMANTIC_CACHE_ENABLED: Whether caching is on (default: True)
        REDIS_URL: Redis connection string

    Example:
        gateway = LLMGateway()
        response = gateway.complete(messages, config)  # Never raises
        async for token in gateway.stream(messages, config):  # Streaming
            print(token, end="", flush=True)
    """

    def __init__(
        self,
        openai_api_key: Optional[str] = None,
        anthropic_api_key: Optional[str] = None,
        redis_client: Optional[redis.Redis] = None,
    ):
        """
        Initialize the LLM Gateway.

        Args:
            openai_api_key: OpenAI API key. If None, uses OPENAI_API_KEY from settings.
            anthropic_api_key: Anthropic API key. If None, uses ANTHROPIC_API_KEY from settings.
            redis_client: Redis client. If None, uses Django's default cache.

        Raises:
            ProviderError: If provider initialization fails.
        """
        logger.info("Initializing LLM Gateway")

        # Get API keys from settings if not provided
        openai_api_key = openai_api_key or settings.OPENAI_API_KEY
        anthropic_api_key = anthropic_api_key or settings.ANTHROPIC_API_KEY

        # Initialize providers
        try:
            self.primary_provider = OpenAIProvider(api_key=openai_api_key)
            self.secondary_provider = AnthropicProvider(api_key=anthropic_api_key)
            logger.info("LLM providers initialized successfully")
        except ProviderError as e:
            logger.error("Failed to initialize providers: %s", str(e))
            raise

        # Initialize Redis client for caching
        if redis_client is None:
            redis_url = getattr(settings, "REDIS_URL", "redis://localhost:6379/0")
            try:
                redis_client = redis.from_url(redis_url, decode_responses=True)
                redis_client.ping()
                logger.info("Redis connected")
            except Exception as e:
                logger.warning("Failed to connect to Redis: %s. Caching will be disabled.", str(e))
                redis_client = None

        # Initialize cache
        self.cache = SemanticCache(redis_client) if redis_client else None

        # Initialize retry engine
        max_retries = getattr(settings, "LLM_MAX_RETRIES", 3)
        self.retry_engine = RetryEngine(max_attempts=max_retries)

        # Initialize fallback chain
        self.fallback_chain = FallbackChain(
            primary=self.primary_provider,
            secondary=self.secondary_provider,
            cache=self.cache or SemanticCache(redis_client or redis.Redis()),
            retry_engine=self.retry_engine,
        )

        logger.info("LLM Gateway initialized successfully")

    def complete(
        self,
        messages: list[Message],
        config: Optional[LLMConfig] = None,
        query_text: Optional[str] = None,
        query: Optional[str] = None,
    ) -> LLMResponse:
        """
        Generate an LLM response (non-streaming).

        Automatically checks semantic cache before calling providers.
        If cache hit, returns immediately without calling the LLM.

        Args:
            messages: Conversation messages.
            config: LLM configuration. If None, uses defaults.
            query_text: Optional query text for cache lookup.

        Returns:
            LLMResponse with the model's output. Never raises.

        Note:
            Response includes provider field indicating which service generated it:
            - "openai": Primary provider
            - "anthropic": Secondary provider
            - "cache": Cached response
            - "degraded": Fallback degraded response
        """
        # Support both `query_text` and `query` parameter names
        query_text = query_text or query

        if config is None:
            model = getattr(settings, "LLM_DEFAULT_MODEL", "gpt-4o-mini")
            timeout = getattr(settings, "LLM_TIMEOUT", 30)
            config = LLMConfig(model=model, timeout_seconds=timeout)

        logger.debug("Gateway.complete() called with model %s", config.model)

        # Try cache first (if enabled and query_text provided)
        if self.cache and query_text:
            try:
                cached_response = self.cache.get(query_text)
                if cached_response:
                    logger.info("Cache hit, returning cached response")
                    return cached_response
            except Exception as e:
                logger.warning("Cache lookup failed: %s. Proceeding without cache.", str(e))

        # Call fallback chain
        response = self.fallback_chain.execute(messages, config)

        # Store successful response in cache
        if self.cache and query_text and response.provider != "degraded":
            try:
                self.cache.set(query_text, response)
            except Exception as e:
                logger.warning("Failed to cache response: %s", str(e))

        return response

    async def stream(
        self,
        messages: list[Message],
        config: Optional[LLMConfig] = None,
    ) -> AsyncIterator[str]:
        """
        Stream an LLM response token-by-token asynchronously.

        Does NOT use the cache (streams fresh response from primary provider).

        Args:
            messages: Conversation messages.
            config: LLM configuration. If None, uses defaults.

        Yields:
            Individual tokens as strings.

        Raises:
            ProviderError: If all retries exhausted.

        Note:
            Only uses the primary provider (OpenAI). Does not fall back to secondary
            because streaming for fallback is complex. The normal complete() method
            handles fallback.
        """
        if config is None:
            model = getattr(settings, "LLM_DEFAULT_MODEL", "gpt-4o-mini")
            timeout = getattr(settings, "LLM_TIMEOUT", 30)
            config = LLMConfig(model=model, timeout_seconds=timeout)

        logger.debug("Gateway.stream() called with model %s", config.model)

        # Stream directly from primary provider (no cache, no fallback for now)
        try:
            async for token in self.primary_provider.stream(messages, config):
                yield token
        except ProviderError as e:
            logger.error("Streaming failed: %s", str(e))
            raise

    def count_tokens(self, messages: list[Message], model: Optional[str] = None) -> int:
        """
        Count tokens in a message list for a given model.

        Uses the primary provider's token counting (usually tiktoken for OpenAI).

        Args:
            messages: Messages to count.
            model: Model name. If None, uses default model.

        Returns:
            Token count as an integer.
        """
        if model is None:
            model = getattr(settings, "LLM_DEFAULT_MODEL", "gpt-4o-mini")

        try:
            return self.primary_provider.count_tokens(messages, model)
        except Exception as e:
            logger.error("Token counting failed: %s", str(e))
            # Return a safe estimate if counting fails
            total_chars = sum(len(msg.content) for msg in messages)
            estimate = total_chars // 4  # Rough estimate
            logger.warning("Returning estimate: %d tokens", estimate)
            return estimate
