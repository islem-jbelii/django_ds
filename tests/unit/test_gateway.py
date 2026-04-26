"""
Unit tests for the gateway module.

Tests cover:
    - Provider implementations (OpenAI, Anthropic)
    - Retry logic with exponential backoff
    - Fallback chain order
    - Semantic cache hit/miss
    - Degraded response on total failure
    - Token counting
"""

import json
import pytest
from unittest.mock import Mock, MagicMock, patch

import respx
import openai

from apps.gateway.providers.openai import OpenAIProvider
from apps.gateway.providers.anthropic import AnthropicProvider
from apps.gateway.exceptions import (
    ProviderRateLimitError,
    ProviderServerError,
    ProviderTimeoutError,
    ProviderAuthError,
)
from apps.gateway.providers.base import Message, Role, LLMConfig, TokenUsage
from apps.gateway.retry import RetryEngine
from apps.gateway.fallback import FallbackChain


class TestOpenAIProvider:
    """Tests for OpenAI provider."""

    @respx.mock
    def test_complete_success(self, mock_llm_response):
        """Test successful OpenAI API call."""
        # Mock the API response
        respx.post("https://api.openai.com/v1/chat/completions").mock(
            return_value=respx.Response(
                status_code=200,
                json={
                    "id": "chatcmpl-123",
                    "object": "chat.completion",
                    "created": 1234567890,
                    "model": "gpt-4o-mini",
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": "The answer is 4.",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                },
            )
        )

        # Also mock the models.list() call for initialization
        respx.get("https://api.openai.com/v1/models").mock(
            return_value=respx.Response(status_code=200, json={"data": []})
        )

        provider = OpenAIProvider(api_key="test-key")
        messages = [Message(role=Role.USER, content="What is 2+2?")]
        config = LLMConfig(model="gpt-4o-mini")

        response = provider.complete(messages, config)

        assert response.content == "The answer is 4."
        assert response.usage.input_tokens == 10
        assert response.usage.output_tokens == 5
        assert response.provider == "openai"
        assert response.model == "gpt-4o-mini"

    @respx.mock
    def test_rate_limit_error(self):
        """Test rate limit error handling."""
        respx.post("https://api.openai.com/v1/chat/completions").mock(
            return_value=respx.Response(
                status_code=429,
                json={"error": {"message": "Rate limit exceeded", "type": "rate_limit_error"}},
                headers={"Retry-After": "60"},
            )
        )
        respx.get("https://api.openai.com/v1/models").mock(
            return_value=respx.Response(status_code=200, json={"data": []})
        )

        provider = OpenAIProvider(api_key="test-key")
        messages = [Message(role=Role.USER, content="What is 2+2?")]
        config = LLMConfig(model="gpt-4o-mini")

        with pytest.raises(ProviderRateLimitError):
            provider.complete(messages, config)

    @respx.mock
    def test_token_counting(self):
        """Test token counting with tiktoken."""
        respx.get("https://api.openai.com/v1/models").mock(
            return_value=respx.Response(status_code=200, json={"data": []})
        )

        provider = OpenAIProvider(api_key="test-key")
        messages = [
            Message(role=Role.SYSTEM, content="You are a helpful assistant"),
            Message(role=Role.USER, content="What is 2+2?"),
        ]

        token_count = provider.count_tokens(messages, "gpt-4o-mini")

        # Token count should be reasonable (non-zero, not excessive)
        assert token_count > 0
        assert token_count < 100


class TestRetryEngine:
    """Tests for retry logic."""

    def test_successful_execution(self):
        """Test successful execution without retries."""
        engine = RetryEngine(max_attempts=3)
        fn = Mock(return_value="success")

        result = engine.execute(fn)

        assert result == "success"
        assert fn.call_count == 1

    def test_retry_on_server_error(self):
        """Test retry on transient server errors."""
        engine = RetryEngine(max_attempts=3, base_delay=0.01)
        fn = Mock(
            side_effect=[
                ProviderServerError("500 error"),
                ProviderServerError("500 error"),
                "success",
            ]
        )

        result = engine.execute(fn)

        assert result == "success"
        assert fn.call_count == 3

    def test_rate_limit_with_retry_after(self):
        """Test rate limit handling with Retry-After header."""
        engine = RetryEngine(max_attempts=2, base_delay=0.01)
        error = ProviderRateLimitError("Rate limited", retry_after=1)
        fn = Mock(side_effect=[error, "success"])

        result = engine.execute(fn)

        assert result == "success"
        assert fn.call_count == 2

    def test_non_retryable_error(self):
        """Test that auth errors are not retried."""
        engine = RetryEngine(max_attempts=3)
        fn = Mock(side_effect=ProviderAuthError("Invalid API key"))

        with pytest.raises(ProviderAuthError):
            engine.execute(fn)

        assert fn.call_count == 1


class TestFallbackChain:
    """Tests for fallback chain."""

    def test_primary_provider_success(self, mock_llm_response):
        """Test successful response from primary provider."""
        primary = Mock()
        primary.complete = Mock(return_value=mock_llm_response())
        secondary = Mock()
        cache = Mock()
        retry_engine = Mock()

        chain = FallbackChain(primary, secondary, cache, retry_engine)
        retry_engine.execute.side_effect = lambda f: f()

        messages = [Message(role=Role.USER, content="test")]
        config = LLMConfig(model="gpt-4o-mini")

        response = chain.execute(messages, config)

        assert response.content == "Mock response"
        assert response.provider == "openai"
        retry_engine.execute.assert_called_once()

    def test_fallback_to_anthropic(self, mock_llm_response):
        """Test fallback to secondary provider when primary fails."""
        primary_error = ProviderServerError("Primary failed")
        primary = Mock()
        secondary = Mock()
        secondary.complete = Mock(return_value=mock_llm_response(provider="anthropic"))
        cache = Mock()
        retry_engine = Mock()
        retry_engine.execute.side_effect = lambda f: (_ for _ in ()).throw(primary_error)

        chain = FallbackChain(primary, secondary, cache, retry_engine)

        messages = [Message(role=Role.USER, content="test")]
        config = LLMConfig(model="gpt-4o-mini")

        response = chain.execute(messages, config)

        assert response.provider == "anthropic"
        secondary.complete.assert_called_once()

    def test_degraded_response_fallback(self):
        """Test degraded response when all providers fail."""
        primary_error = ProviderServerError("Primary failed")
        primary = Mock()
        secondary_error = ProviderServerError("Secondary failed")
        secondary = Mock()
        cache = Mock()
        cache.get.return_value = None  # No cached response
        retry_engine = Mock()
        retry_engine.execute.side_effect = lambda f: (_ for _ in ()).throw(primary_error)

        chain = FallbackChain(primary, secondary, cache, retry_engine)
        secondary.complete.side_effect = secondary_error

        messages = [Message(role=Role.USER, content="test")]
        config = LLMConfig(model="gpt-4o-mini")

        response = chain.execute(messages, config)

        assert response.provider == "degraded"
        assert "temporarily unavailable" in response.content.lower()


@pytest.mark.django_db
class TestSemanticCache:
    """Tests for semantic caching."""

    @patch("apps.gateway.cache.SemanticCache._get_embedding")
    def test_cache_miss(self, mock_get_embedding, mock_redis):
        """Test cache miss (no similar query exists)."""
        from apps.gateway.cache import SemanticCache

        mock_get_embedding.return_value = [0.1, 0.2, 0.3]
        mock_redis.smembers.return_value = set()

        cache = SemanticCache(mock_redis)
        result = cache.get("What is 2+2?")

        assert result is None
        mock_get_embedding.assert_called_once()

    @patch("apps.gateway.cache.SemanticCache._get_embedding")
    def test_cache_hit(self, mock_get_embedding, mock_llm_response, mock_redis):
        """Test cache hit (similar query found)."""
        from apps.gateway.cache import SemanticCache

        mock_embedding = [0.1, 0.2, 0.3]
        mock_get_embedding.return_value = mock_embedding

        # Set up cached response
        response = mock_llm_response()
        response_json = json.dumps({
            "content": "2+2 = 4",
            "model": "gpt-4o-mini",
            "provider": "openai",
            "finish_reason": "stop",
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "tool_calls": [],
        })

        # Mock Redis to return a high-similarity embedding
        mock_redis.smembers.return_value = {b"sc:key1"}
        mock_redis.get.side_effect = lambda key: {
            "sc:key1:embed": json.dumps([0.09, 0.21, 0.31]),  # Very similar
            "sc:key1:resp": response_json,
        }.get(key)

        cache = SemanticCache(mock_redis)
        result = cache.get("What is 2+2?")

        assert result is not None
        assert result.content == "2+2 = 4"

