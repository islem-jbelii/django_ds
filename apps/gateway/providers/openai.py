"""
OpenAI LLM provider implementation.

Implements the AbstractLLMProvider interface using the OpenAI Python SDK.
Handles token counting via tiktoken and maps OpenAI exceptions to gateway exceptions.
"""

import json
import logging
from typing import Any, AsyncIterator

import openai
import tiktoken
from openai import OpenAI, AsyncOpenAI
from openai.types.chat import ChatCompletionMessage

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


class OpenAIProvider(AbstractLLMProvider):
    """
    OpenAI LLM provider.

    Supports all OpenAI models including GPT-4o, GPT-4 Turbo, and GPT-3.5 Turbo.
    Implements automatic tool call handling and streaming responses.

    Args:
        api_key: OpenAI API key. If None, uses OPENAI_API_KEY env var.

    Raises:
        ProviderAuthError: If the API key is invalid or missing.
    """

    SUPPORTED_MODELS = {
        "gpt-4o",
        "gpt-4o-mini",
        "gpt-4-turbo",
        "gpt-4",
        "gpt-3.5-turbo",
        "text-embedding-3-small",
        "text-embedding-3-large",
    }

    def __init__(self, api_key: str | None = None):
        """Initialize the OpenAI provider."""
        try:
            self.client = OpenAI(api_key=api_key)
            self.async_client = AsyncOpenAI(api_key=api_key)
            # Test the API key by making a minimal call
            self.client.models.list()
            logger.info("OpenAI provider initialized successfully")
        except openai.AuthenticationError as e:
            logger.error("OpenAI authentication failed: %s", str(e))
            raise ProviderAuthError(f"Invalid OpenAI API key: {e}") from e

    def _convert_messages_to_openai(self, messages: list[Message]) -> list[dict[str, Any]]:
        """
        Convert gateway Message objects to OpenAI API format.

        Args:
            messages: List of gateway Message objects.

        Returns:
            List of dictionaries compatible with OpenAI ChatCompletion API.
        """
        result = []
        for msg in messages:
            openai_msg = {
                "role": msg.role.value,
                "content": msg.content,
            }
            if msg.tool_call_id:
                openai_msg["tool_call_id"] = msg.tool_call_id
            if msg.name:
                openai_msg["name"] = msg.name
            result.append(openai_msg)
        return result

    def _handle_error(self, error: Exception) -> None:
        """
        Map OpenAI SDK exceptions to gateway-specific exceptions.

        Args:
            error: Exception raised by the OpenAI SDK.

        Raises:
            ProviderError (or subclass): Mapped gateway exception.
        """
        if isinstance(error, openai.RateLimitError):
            retry_after = getattr(error, "retry_after", None)
            logger.warning("OpenAI rate limit hit. Retry after: %s", retry_after)
            raise ProviderRateLimitError(str(error), retry_after=retry_after) from error

        elif isinstance(error, openai.APIStatusError):
            if error.status_code >= 500:
                logger.warning("OpenAI server error (%d): %s", error.status_code, str(error))
                raise ProviderServerError(str(error)) from error
            elif error.status_code == 401:
                logger.error("OpenAI authentication error: %s", str(error))
                raise ProviderAuthError(str(error)) from error
            else:
                logger.warning("OpenAI client error (%d): %s", error.status_code, str(error))
                raise ProviderBadRequestError(str(error)) from error

        elif isinstance(error, openai.APITimeoutError):
            logger.warning("OpenAI request timed out")
            raise ProviderTimeoutError(str(error)) from error

        elif isinstance(error, openai.APIConnectionError):
            logger.warning("OpenAI connection error: %s", str(error))
            raise ProviderTimeoutError(str(error)) from error

        else:
            logger.error("Unmapped OpenAI error: %s", str(error))
            raise ProviderServerError(f"Unexpected OpenAI error: {error}") from error

    def complete(self, messages: list[Message], config: LLMConfig) -> LLMResponse:
        """
        Generate a response from OpenAI synchronously.

        Args:
            messages: Conversation messages.
            config: LLM configuration.

        Returns:
            LLMResponse with the model's output and usage.

        Raises:
            ProviderError: If the API call fails.
        """
        try:
            logger.debug("Calling OpenAI API with model %s", config.model)

            response = self.client.chat.completions.create(
                model=config.model,
                messages=self._convert_messages_to_openai(messages),
                max_tokens=config.max_tokens,
                temperature=config.temperature,
                top_p=config.top_p,
                frequency_penalty=config.frequency_penalty,
                timeout=config.timeout_seconds,
            )

            logger.debug("Received response from OpenAI")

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
                provider="openai",
                tool_calls=tool_calls,
                finish_reason=response.choices[0].finish_reason or "stop",
                raw=response.model_dump(),
            )

        except Exception as e:
            self._handle_error(e)

    async def stream(self, messages: list[Message], config: LLMConfig) -> AsyncIterator[str]:
        """
        Stream a response from OpenAI asynchronously, yielding tokens one at a time.

        Args:
            messages: Conversation messages.
            config: LLM configuration.

        Yields:
            Individual tokens as strings.

        Raises:
            ProviderError: If the API call fails.
        """
        try:
            logger.debug("Streaming from OpenAI API with model %s", config.model)

            async with self.async_client.chat.completions.stream(
                model=config.model,
                messages=self._convert_messages_to_openai(messages),
                max_tokens=config.max_tokens,
                temperature=config.temperature,
                top_p=config.top_p,
                frequency_penalty=config.frequency_penalty,
                timeout=config.timeout_seconds,
            ) as stream:
                async for text in stream.text_stream:
                    yield text

        except Exception as e:
            self._handle_error(e)

    def count_tokens(self, messages: list[Message], model: str) -> int:
        """
        Count tokens in a message list using tiktoken.

        This is a local operation (no API call). Counts based on the exact
        message format that OpenAI expects.

        Args:
            messages: Messages to count.
            model: Model name (used to select the correct tokenizer).

        Returns:
            Total token count.
        """
        try:
            encoding = tiktoken.encoding_for_model(model)
        except KeyError:
            logger.warning("Unknown model %s, using cl100k_base encoding", model)
            encoding = tiktoken.get_encoding("cl100k_base")

        # Count tokens for each message
        total_tokens = 0

        # Add tokens for each message
        for message in messages:
            # Each message has a 4-token overhead (role, content, etc.)
            total_tokens += 4
            # Add content tokens
            total_tokens += len(encoding.encode(message.content))

        # Add tokens for the reply metadata (messages followed by assistant completion)
        total_tokens += 4

        logger.debug("Token count for model %s: %d tokens", model, total_tokens)
        return total_tokens
