"""
Django REST Framework serializers for API requests and responses.

Defines the Serializer classes for request validation and response formatting.
"""

import logging
from typing import Optional
from uuid import UUID

from rest_framework import serializers

logger = logging.getLogger(__name__)


class QueryRequestSerializer(serializers.Serializer):
    """
    Validates incoming query requests.

    Fields:
        query: The user's question or prompt (required, 1–4000 chars).
        session_id: Optional session UUID for conversation continuity.

    Example:
        serializer = QueryRequestSerializer(data=request.data)
        if serializer.is_valid():
            query = serializer.validated_data['query']
            session_id = serializer.validated_data['session_id']
    """

    query = serializers.CharField(
        min_length=1,
        max_length=4000,
        required=True,
        help_text="User query (1–4000 characters)",
    )
    session_id = serializers.UUIDField(
        required=False,
        allow_null=True,
        help_text="Optional session ID for conversation continuity",
    )

    def validate_query(self, value: str) -> str:
        """
        Validate and normalize the query.

        Args:
            value: The query string.

        Returns:
            Normalized query (trimmed whitespace).

        Raises:
            ValidationError: If query is invalid.
        """
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Query cannot be empty or whitespace only.")
        return value


class QueryResponseSerializer(serializers.Serializer):
    """
    Formats the response returned to the client.

    Fields:
        answer: The LLM's response text.
        session_id: The session UUID.
        request_id: Unique request identifier (UUID).
        fallback_used: Whether a fallback handler was used (boolean).
        truncation_applied: Whether context was truncated (boolean).
        cost_usd: Estimated cost in USD (float).
        latency_ms: Response time in milliseconds (integer).
        confidence: Optional confidence score (0.0–1.0).

    Example:
        data = {
            "answer": "2+2 = 4",
            "session_id": "...",
            "request_id": "...",
            "fallback_used": false,
            "truncation_applied": false,
            "cost_usd": 0.000195,
            "latency_ms": 1234,
            "confidence": 0.95,
        }
        serializer = QueryResponseSerializer(data=data)
    """

    answer = serializers.CharField(
        help_text="The LLM's answer text",
    )
    session_id = serializers.UUIDField(
        required=False,
        allow_null=True,
        help_text="Session UUID",
    )
    request_id = serializers.UUIDField(
        help_text="Unique request ID",
    )
    fallback_used = serializers.BooleanField(
        help_text="Whether a fallback provider was used",
    )
    truncation_applied = serializers.BooleanField(
        help_text="Whether context was truncated",
    )
    cost_usd = serializers.FloatField(
        help_text="Estimated cost in USD",
    )
    latency_ms = serializers.IntegerField(
        help_text="Response latency in milliseconds",
    )
    confidence = serializers.FloatField(
        required=False,
        allow_null=True,
        help_text="Optional confidence score (0.0–1.0)",
    )

    def validate_confidence(self, value: Optional[float]) -> Optional[float]:
        """Validate confidence is between 0.0 and 1.0."""
        if value is not None and not (0.0 <= value <= 1.0):
            raise serializers.ValidationError("Confidence must be between 0.0 and 1.0")
        return value

    def validate_cost_usd(self, value: float) -> float:
        """Validate cost is non-negative."""
        if value < 0:
            raise serializers.ValidationError("Cost cannot be negative")
        return value

    def validate_latency_ms(self, value: int) -> int:
        """Validate latency is positive."""
        if value < 0:
            raise serializers.ValidationError("Latency cannot be negative")
        return value
