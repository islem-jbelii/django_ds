"""
Anthropic LLM provider implementation.

Implements the AbstractLLMProvider interface using the Anthropic Python SDK.
Handles the difference in system prompt handling (Anthropic uses a separate parameter).
"""

import json
import logging
from typing import Any, AsyncIterator

import anthropic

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


class AnthropicProvider(AbstractLLMProvider):
    """
    Anthropic LLM provider (Claude).

    Supports Claude 3 family models (Opus, Sonnet, Haiku).
    Key difference from OpenAI: system prompt is passed as a separate parameter,
    not as a message in the list.

    Args:
        api_key: Anthropic API key. If None, uses ANTHROPIC_API_KEY env var.

    Raises:
        ProviderAuthError: If the API key is invalid or missing.
    """

    SUPPORTED_MODELS = {
        "claude-3-opus-20240229",
        "claude-3-sonnet-20240229",
        "claude-3-haiku-20240307",
        "claude-3-5-sonnet-20241022",
    }

    def __init__(self, api_key: str | None = None):
        """Initialize the Anthropic provider."""
        try:
            self.client = anthropic.Anthropic(api_key=api_key)
            self.async_client = anthropic.AsyncAnthropic(api_key=api_key)
            logger.info("Anthropic provider initialized successfully")
        except anthropic.AuthenticationError as e:
            logger.error("Anthropic authentication failed: %s", str(e))
            raise ProviderAuthError(f"Invalid Anthropic API key: {e}") from e

    def _extract_system_prompt(self, messages: list[Message]) -> tuple[str, list[Message]]:
        """
        Extract system prompt from messages.

        Anthropic requires the system prompt as a separate parameter.
        This method extracts any system role message and returns it separately.

        Args:
            messages: List of messages (may contain a system message).

        Returns:
            Tuple of (system_prompt, remaining_messages).
            If no system message, returns ("", original_messages).
        """
        if not messages:
            return "", []

        if messages[0].role_value == "system":
            return messages[0].content, messages[1:]

        return "", messages

    def _convert_messages_to_anthropic(
        self, messages: list[Message]
    ) -> list[dict[str, Any]]:
        """
        Convert gateway Message objects to Anthropic API format.

        Args:
            messages: List of messages (system message already extracted).

        Returns:
            List of dictionaries compatible with Anthropic Messages API.
        """
        result = []
        for msg in messages:
            # Skip system messages (handled separately)
            if msg.role_value == "system":
                continue

            anthropic_msg = {
                "role": msg.role_value,
                "content": msg.content,
            }
            
            result.append(anthropic_msg)
        return result

    def _handle_error(self, error: Exception) -> None:
        """
        Map Anthropic SDK exceptions to gateway-specific exceptions.

        Args:
            error: Exception raised by the Anthropic SDK.

        Raises:
            ProviderError (or subclass): Mapped gateway exception.
        """
        if isinstance(error, anthropic.RateLimitError):
            # Anthropic returns retry_after in the response
            retry_after = getattr(error, "retry_after", None)
            logger.warning("Anthropic rate limit hit. Retry after: %s", retry_after)
            raise ProviderRateLimitError(str(error), retry_after=retry_after) from error

        elif isinstance(error, anthropic.APIStatusError):
            if error.status_code >= 500:
                logger.warning("Anthropic server error (%d): %s", error.status_code, str(error))
                raise ProviderServerError(str(error)) from error
            elif error.status_code == 401:
                logger.error("Anthropic authentication error: %s", str(error))
                raise ProviderAuthError(str(error)) from error
            else:
                logger.warning("Anthropic client error (%d): %s", error.status_code, str(error))
                raise ProviderBadRequestError(str(error)) from error

        elif isinstance(error, anthropic.APITimeoutError):
            logger.warning("Anthropic request timed out")
            raise ProviderTimeoutError(str(error)) from error

        elif isinstance(error, anthropic.APIConnectionError):
            logger.warning("Anthropic connection error: %s", str(error))
            raise ProviderTimeoutError(str(error)) from error

        else:
            logger.error("Unmapped Anthropic error: %s", str(error))
            raise ProviderServerError(f"Unexpected Anthropic error: {error}") from error

    def complete(self, messages: list[Message], config: LLMConfig) -> LLMResponse:
        """
        Generate a response from Anthropic synchronously.

        Args:
            messages: Conversation messages.
            config: LLM configuration.

        Returns:
            LLMResponse with the model's output and usage.

        Raises:
            ProviderError: If the API call fails.
        """
        try:
            logger.debug("Calling Anthropic API with model %s", config.model)

            system_prompt, non_system_messages = self._extract_system_prompt(messages)

            response = self.client.messages.create(
                model=config.model,
                max_tokens=config.max_tokens,
                system=system_prompt,
                messages=self._convert_messages_to_anthropic(non_system_messages),
                temperature=config.temperature,
                top_p=config.top_p,
                timeout=config.timeout_seconds,
            )

            logger.debug("Received response from Anthropic")

            # Extract content (Anthropic returns a list of content blocks)
            content = ""
            tool_calls = []
            if response.content:
                for block in response.content:
                    if block.type == "text":
                        content += block.text
                    elif block.type == "tool_use":
                        tool_calls.append(
                            ToolCall(
                                id=block.id,
                                name=block.name,
                                arguments=block.input or {},
                            )
                        )

            return LLMResponse(
                content=content,
                usage=TokenUsage(
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                ),
                model=response.model,
                provider="anthropic",
                tool_calls=tool_calls,
                finish_reason=response.stop_reason or "stop",
                raw={
                    "id": response.id,
                    "stop_reason": response.stop_reason,
                },
            )

        except Exception as e:
            self._handle_error(e)

    async def stream(self, messages: list[Message], config: LLMConfig) -> AsyncIterator[str]:
        """
        Stream a response from Anthropic asynchronously, yielding tokens.

        Args:
            messages: Conversation messages.
            config: LLM configuration.

        Yields:
            Individual tokens as strings.

        Raises:
            ProviderError: If the API call fails.
        """
        try:
            logger.debug("Streaming from Anthropic API with model %s", config.model)

            system_prompt, non_system_messages = self._extract_system_prompt(messages)

            with self.client.messages.stream(
                model=config.model,
                max_tokens=config.max_tokens,
                system=system_prompt,
                messages=self._convert_messages_to_anthropic(non_system_messages),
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
        Count tokens in a message list using Anthropic's API.

        Args:
            messages: Messages to count.
            model: Model name.

        Returns:
            Total token count.
        """
        try:
            logger.debug("Counting tokens with Anthropic API for model %s", model)

            system_prompt, non_system_messages = self._extract_system_prompt(messages)

            # Use Anthropic's token counting API
            response = self.client.messages.count_tokens(
                model=model,
                system=system_prompt,
                messages=self._convert_messages_to_anthropic(non_system_messages),
            )

            return response.input_tokens

        except Exception as e:
            logger.error("Failed to count tokens with Anthropic: %s", str(e))
            # Fall back to a rough estimate
            total_chars = sum(len(msg.content) for msg in messages)
            estimated_tokens = total_chars // 4  # Rough estimate: 1 token ≈ 4 chars
            logger.warning("Using estimate: %d tokens for %d characters", estimated_tokens, total_chars)
            return estimated_tokens
