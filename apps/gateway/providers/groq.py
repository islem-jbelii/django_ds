"""
Groq LLM provider implementation.

Implements the AbstractLLMProvider interface using the Groq Python SDK.
Groq provides an OpenAI-compatible API for fast LLM inference.
"""

import json
import logging
from typing import Any, AsyncIterator

from groq import Groq, AsyncGroq
import groq

from apps.gateway.exceptions import (
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderRateLimitError,
    ProviderServerError,
    ProviderTimeoutError,
)
from apps.gateway.providers.base import (
    AbstractLLMProvider,
    LLMConfig,
    LLMResponse,
    Message,
    Role,
    ToolCall,
    TokenUsage,
)

logger = logging.getLogger(__name__)


class GroqProvider(AbstractLLMProvider):
    """
    Groq LLM provider.

    Supports fast inference with models like:
    - llama-3.1-70b-versatile
    - llama-3.1-8b-instant
    - mixtral-8x7b-32768

    Args:
        api_key: Groq API key. If None, uses GROQ_API_KEY env var.

    Raises:
        ProviderAuthError: If the API key is invalid or missing.
    """

    SUPPORTED_MODELS = {
        "llama-3.1-70b-versatile",
        "llama-3.1-8b-instant",
        "llama-3.2-90b-vision-preview",
        "mixtral-8x7b-32768",
        "gemma-7b-it",
    }

    def __init__(self, api_key: str | None = None):
        """Initialize the Groq provider."""
        try:
            self.client = Groq(api_key=api_key)
            self.async_client = AsyncGroq(api_key=api_key)
            logger.info("Groq provider initialized successfully")
        except groq.AuthenticationError as e:
            logger.error("Groq authentication failed: %s", str(e))
            raise ProviderAuthError(f"Invalid Groq API key: {e}") from e

    def _convert_messages_to_groq(self, messages: list[Message]) -> list[dict[str, Any]]:
        """
        Convert gateway Message objects to Groq API format.

        Args:
            messages: List of gateway Message objects.

        Returns:
            List of dictionaries compatible with Groq ChatCompletion API.
        """
        result = []
        for msg in messages:
            groq_msg = {
                "role": msg.role_value,
                "content": msg.content,
            }
            if msg.tool_call_id:
                groq_msg["tool_call_id"] = msg.tool_call_id
            if msg.name:
                groq_msg["name"] = msg.name
            result.append(groq_msg)
        return result

    def _handle_error(self, error: Exception) -> None:
        """
        Map Groq SDK exceptions to gateway-specific exceptions.

        Args:
            error: Exception raised by the Groq SDK.

        Raises:
            ProviderError (or subclass): Mapped gateway exception.
        """
        if isinstance(error, groq.RateLimitError):
            retry_after = getattr(error, "retry_after", None)
            logger.warning("Groq rate limit hit. Retry after: %s", retry_after)
            raise ProviderRateLimitError(str(error), retry_after=retry_after) from error

        elif isinstance(error, groq.APIStatusError):
            if error.status_code >= 500:
                logger.warning("Groq server error (%d): %s", error.status_code, str(error))
                raise ProviderServerError(str(error)) from error
            elif error.status_code == 401:
                logger.error("Groq authentication error: %s", str(error))
                raise ProviderAuthError(str(error)) from error
            else:
                logger.warning("Groq client error (%d): %s", error.status_code, str(error))
                raise ProviderBadRequestError(str(error)) from error

        elif isinstance(error, groq.APITimeoutError):
            logger.warning("Groq request timed out")
            raise ProviderTimeoutError(str(error)) from error

        elif isinstance(error, groq.APIConnectionError):
            logger.warning("Groq connection error: %s", str(error))
            raise ProviderTimeoutError(str(error)) from error

        else:
            logger.error("Unmapped Groq error: %s", str(error))
            raise ProviderServerError(f"Unexpected Groq error: {error}") from error

    def complete(self, messages: list[Message], config: LLMConfig) -> LLMResponse:
        """
        Generate a response from Groq synchronously.

        Args:
            messages: Conversation messages.
            config: LLM configuration.

        Returns:
            LLMResponse with the model's output and usage.

        Raises:
            ProviderError: If the API call fails.
        """
        try:
            logger.debug("Calling Groq API with model %s", config.model)

            response = self.client.chat.completions.create(
                model=config.model,
                messages=self._convert_messages_to_groq(messages),
                max_tokens=config.max_tokens,
                temperature=config.temperature,
                top_p=config.top_p,
                timeout=config.timeout_seconds,
            )

            logger.debug("Received response from Groq")

            # Extract tool calls if present
            tool_calls = []
            if response.choices[0].message.tool_calls:
                for tc in response.choices[0].message.tool_calls:
                    try:
                        args = json.loads(tc.function.arguments)
                    except (json.JSONDecodeError, AttributeError):
                        args = {}
                    tool_calls.append(
                        ToolCall(
                            id=tc.id,
                            name=tc.function.name,
                            arguments=args,
                        )
                    )

            return LLMResponse(
                content=response.choices[0].message.content or "",
                usage=TokenUsage(
                    input_tokens=response.usage.prompt_tokens,
                    output_tokens=response.usage.completion_tokens,
                ),
                model=response.model,
                provider="groq",
                tool_calls=tool_calls,
                finish_reason=response.choices[0].finish_reason or "stop",
                raw=response.model_dump(),
            )

        except Exception as e:
            self._handle_error(e)

    async def stream(self, messages: list[Message], config: LLMConfig) -> AsyncIterator[str]:
        """
        Stream a response from Groq asynchronously, yielding tokens one at a time.

        Args:
            messages: Conversation messages.
            config: LLM configuration.

        Yields:
            Individual tokens as strings.

        Raises:
            ProviderError: If the API call fails.
        """
        try:
            logger.debug("Streaming from Groq API with model %s", config.model)

            with self.client.chat.completions.stream(
                model=config.model,
                messages=self._convert_messages_to_groq(messages),
                max_tokens=config.max_tokens,
                temperature=config.temperature,
                top_p=config.top_p,
                timeout=config.timeout_seconds,
            ) as stream:
                for text in stream.text_stream:
                    yield text

        except Exception as e:
            self._handle_error(e)

    def count_tokens(self, messages: list[Message], model: str) -> int:
        """
        Estimate token count for a message list.

        Groq doesn't provide a token counting API, so we use a rough estimate
        based on character count (approximately 1 token per 4 characters).

        Args:
            messages: Messages to count.
            model: Model name (for reference).

        Returns:
            Estimated token count.
        """
        total_chars = 0
        
        for message in messages:
            # Add overhead for message structure
            total_chars += len(message.role_value) + 4
            # Add content length
            total_chars += len(message.content)

        # Rough estimate: 1 token ≈ 4 characters
        estimated_tokens = max(total_chars // 4, 1)
        
        logger.debug("Estimated token count for model %s: %d tokens", model, estimated_tokens)
        return estimated_tokens
