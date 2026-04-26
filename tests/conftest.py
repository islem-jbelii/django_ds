"""
Pytest configuration and shared fixtures for all tests.

Fixtures:
    - auth_user: Test user for authenticated requests
    - api_client: DRF test client with JWT token
    - mock_llm_response: Factory for fake LLMResponse objects
    - mock_redis: In-memory Redis mock
"""

import pytest
import os
import respx
import httpx
from uuid import uuid4
from unittest.mock import Mock

from django.contrib.auth.models import User
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.gateway.providers.base import LLMResponse, TokenUsage


@pytest.fixture
def auth_user():
    """Create a test user for authenticated requests."""
    user = User.objects.create_user(
        username="testuser",
        email="testuser@example.com",
        password="testpassword123",
    )
    return user


@pytest.fixture
def api_client(auth_user):
    """Create an authenticated DRF test client with JWT token."""
    client = APIClient()
    token = AccessToken.for_user(auth_user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    client.user = auth_user
    return client


@pytest.fixture
def mock_llm_response():
    """Factory function to create mock LLMResponse objects."""

    def factory(
        content: str = "Mock response",
        model: str = "gpt-4o-mini",
        provider: str = "openai",
        input_tokens: int = 10,
        output_tokens: int = 20,
        tool_calls: list = None,
        finish_reason: str = "stop",
    ):
        return LLMResponse(
            content=content,
            model=model,
            provider=provider,
            usage=TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            ),
            tool_calls=tool_calls or [],
            finish_reason=finish_reason,
            raw={},
        )

    return factory


@pytest.fixture
def mock_redis():
    """Mock Redis client for testing without a real Redis server."""
    from unittest.mock import Mock, MagicMock

    redis_mock = Mock()
    redis_mock.get = MagicMock(return_value=None)
    redis_mock.set = MagicMock(return_value=True)
    redis_mock.setex = MagicMock(return_value=True)
    redis_mock.sadd = MagicMock(return_value=1)
    redis_mock.smembers = MagicMock(return_value=set())
    redis_mock.ping = MagicMock(return_value=True)
    redis_mock.pipeline = MagicMock()
    redis_mock.pipeline.return_value.__enter__ = MagicMock()
    redis_mock.pipeline.return_value.__exit__ = MagicMock()
    return redis_mock


@pytest.fixture(autouse=True)
def _use_locmem_cache(settings):
    """Override cache backend to use local memory for tests (no Redis needed)."""
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }


pytest_plugins = ["pytest_django"]

# Ensure test environment has API keys for SDKs
os.environ.setdefault("OPENAI_API_KEY", os.environ.get("OPENAI_API_KEY", "sk-placeholder-for-tests"))
os.environ.setdefault("ANTHROPIC_API_KEY", os.environ.get("ANTHROPIC_API_KEY", "sk-placeholder-for-tests"))

# Some respx versions expose an alias for httpx.Response; provide it if missing
if not hasattr(respx, "Response"):
    respx.Response = httpx.Response

