"""
Base classes and data types for LLM providers.

Defines the abstract contract that all LLM providers must implement,
as well as the core data structures used throughout the gateway module.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Iterator, Optional

logger = logging.getLogger(__name__)


class Role(str, Enum):
    """Standard chat message roles compatible with OpenAI and Anthropic APIs."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class Message:
    """
    A single chat message in a conversation.

    Attributes:
        role: The message role (system, user, assistant, or tool).
              Accepts both Role enum and plain string values.
        content: The message content as a string.
        tool_call_id: Optional identifier for tool calls (role must be 'tool').
        tool_calls: Optional list of tool calls (from LLM response).
        name: Optional name field for tool responses.
    """

    role: Role | str
    content: str
    tool_call_id: Optional[str] = None
    tool_calls: Optional[list] = None
    name: Optional[str] = None

    def __post_init__(self):
        if isinstance(self.role, str) and not isinstance(self.role, Role):
            try:
                self.role = Role(self.role)
            except ValueError:
                pass

    @property
    def role_value(self) -> str:
        """Return the string value of the role, whether it's an Enum or str."""
        return self.role.value if isinstance(self.role, Role) else self.role

    def to_dict(self) -> dict[str, Any]:
        """Convert message to dictionary format for API calls."""
        result = {"role": self.role_value, "content": self.content}
        if self.tool_call_id:
            result["tool_call_id"] = self.tool_call_id
        if self.name:
            result["name"] = self.name
        return result


@dataclass
class LLMConfig:
    """
    Configuration for an LLM call.

    Attributes:
        model: Model identifier (e.g., 'gpt-4o-mini', 'claude-3-sonnet').
        max_tokens: Maximum tokens in the response.
        temperature: Sampling temperature (0.0–2.0). 0.0 = deterministic.
        timeout_seconds: Total timeout for the request.
        stream: Whether to stream the response token-by-token.
        top_p: Top-p sampling parameter (alternative to temperature).
        frequency_penalty: Penalty for repeated tokens (OpenAI only).
    """

    model: str
    max_tokens: int = 2048
    temperature: float = 0.7
    timeout_seconds: int = 30
    stream: bool = False
    top_p: float = 1.0
    frequency_penalty: float = 0.0


@dataclass
class TokenUsage:
    """
    Token usage statistics for an LLM response.

    Attributes:
        input_tokens: Tokens consumed by the prompt.
        output_tokens: Tokens generated in the response.
    """

    input_tokens: int
    output_tokens: int

    @property
    def total_tokens(self) -> int:
        """Total tokens (input + output)."""
        return self.input_tokens + self.output_tokens

    def cost_usd(self, provider: str, model: str) -> float:
        """
        Calculate the cost of this usage in USD.

        Args:
            provider: Provider name ('openai', 'anthropic', etc.).
            model: Model name.

        Returns:
            Cost in USD as a float. Returns 0.0 if pricing is unknown.

        Note:
            This is a placeholder. In production, integrate with a pricing service.
        """
        # Pricing per 1M tokens (as of early 2025)
        pricing = {
            ("openai", "gpt-4o-mini"): {"input": 0.15, "output": 0.60},
            ("openai", "gpt-4o"): {"input": 5.00, "output": 15.00},
            ("openai", "text-embedding-3-small"): {"input": 0.02, "output": 0.0},
            ("anthropic", "claude-3-sonnet"): {"input": 3.00, "output": 15.00},
            ("anthropic", "claude-3-opus"): {"input": 15.00, "output": 75.00},
        }

        key = (provider.lower(), model.lower())
        if key not in pricing:
            logger.warning(
                "Unknown pricing for %s:%s, returning 0.0", provider, model
            )
            return 0.0

        rates = pricing[key]
        input_cost = (self.input_tokens / 1_000_000) * rates["input"]
        output_cost = (self.output_tokens / 1_000_000) * rates["output"]
        return input_cost + output_cost


@dataclass
class ToolCall:
    """
    Represents a tool call made by the LLM.

    Attributes:
        id: Unique identifier for this tool call.
        name: Name of the tool to call.
        arguments: JSON object of arguments (as dict).
    """

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    """
    Response from an LLM provider.

    Attributes:
        content: The response text content.
        usage: Token usage statistics.
        model: The model that generated the response.
        provider: The provider name ('openai', 'anthropic', etc.).
        tool_calls: List of tool calls requested by the LLM (if any).
        finish_reason: Reason the LLM stopped ('stop', 'tool_calls', 'length', etc.).
        raw: Raw response object from the provider SDK (for debugging).
    """

    content: str
    usage: TokenUsage
    model: str
    provider: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    raw: dict[str, Any] = field(default_factory=dict)


class AbstractLLMProvider(ABC):
    """
    Abstract base class for LLM providers.

    Subclasses must implement:
        - complete(): Sync non-streaming completion
        - stream(): Async streaming completion
        - count_tokens(): Local token counting

    All exceptions must be mapped to gateway-specific exception types
    (e.g., openai.RateLimitError → ProviderRateLimitError).
    """

    @abstractmethod
    def complete(self, messages: list[Message], config: LLMConfig) -> LLMResponse:
        """
        Generate an LLM response synchronously (non-streaming).

        Args:
            messages: List of chat messages (conversation context).
            config: Configuration for this request.

        Returns:
            LLMResponse with the model's output and usage statistics.

        Raises:
            ProviderError (or subclass): If the provider call fails.
        """
        pass

    @abstractmethod
    async def stream(self, messages: list[Message], config: LLMConfig) -> AsyncIterator[str]:
        """
        Generate an LLM response asynchronously, streaming tokens.

        Args:
            messages: List of chat messages (conversation context).
            config: Configuration for this request.

        Yields:
            Individual tokens as strings.

        Raises:
            ProviderError (or subclass): If the provider call fails.
        """
        pass

    @abstractmethod
    def count_tokens(self, messages: list[Message], model: str) -> int:
        """
        Count tokens in a message list for the given model.

        This should be a fast local operation (no API call).

        Args:
            messages: List of chat messages.
            model: Model name for which to count tokens.

        Returns:
            Total token count as an integer.

        Raises:
            ProviderError: If token counting fails (rare).
        """
        pass
