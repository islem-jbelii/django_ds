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
    """Validates incoming query requests."""

    query = serializers.CharField(
        min_length=1,
        max_length=4000,
        required=True,
        help_text="User query (1-4000 characters)",
    )
    session_id = serializers.UUIDField(
        required=False,
        allow_null=True,
        help_text="Optional session ID for conversation continuity",
    )
    workflow = serializers.ChoiceField(
        choices=["default", "safe", "math"],
        default="default",
        required=False,
        help_text="Workflow preset to use",
    )

    def validate_query(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Query cannot be empty or whitespace only.")
        return value


class QueryResponseSerializer(serializers.Serializer):
    """Formats the response returned to the client."""

    answer = serializers.CharField()
    request_id = serializers.CharField()
    session_id = serializers.CharField()
    fallback_used = serializers.BooleanField()
    truncation_applied = serializers.BooleanField()
    tool_calls_made = serializers.ListField(
        child=serializers.CharField(), required=False, default=list
    )
    cost_usd = serializers.FloatField()
    latency_ms = serializers.IntegerField()
    confidence = serializers.FloatField(allow_null=True, required=False)
    provider_used = serializers.CharField(required=False, default="")
