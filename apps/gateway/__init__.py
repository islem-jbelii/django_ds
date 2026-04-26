"""
Gateway module — LLM provider abstraction layer.

This module provides a unified interface for interacting with multiple LLM providers
(OpenAI, Anthropic) with features including semantic caching, automatic retries,
and graceful fallback chains.

Public exports:
    - LLMGateway: Main entry point for all LLM calls
    - Message, Role, LLMConfig, LLMResponse: Core data types
    - ProviderError and subclasses: Exception hierarchy
"""

from apps.gateway.gateway import LLMGateway
from apps.gateway.providers.base import LLMConfig, LLMResponse, Message, Role
from apps.gateway.exceptions import (
    ProviderError,
    ProviderRateLimitError,
    ProviderServerError,
    ProviderTimeoutError,
    ProviderAuthError,
    ProviderBadRequestError,
    CacheError,
    FallbackError,
)

__all__ = [
    "LLMGateway",
    "Message",
    "Role",
    "LLMConfig",
    "LLMResponse",
    "ProviderError",
    "ProviderRateLimitError",
    "ProviderServerError",
    "ProviderTimeoutError",
    "ProviderAuthError",
    "ProviderBadRequestError",
    "CacheError",
    "FallbackError",
]
