"""
REST API views for QueryForge.

Defines endpoints for querying the LLM system.
"""

import logging
import uuid
from typing import Optional

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.serializers import QueryRequestSerializer, QueryResponseSerializer
from apps.api.throttling import AuthenticatedUserRateThrottle, AnonymousUserRateThrottle
from apps.gateway import LLMGateway, Message, Role, LLMConfig

logger = logging.getLogger(__name__)


class QueryView(APIView):
    """
    Main query endpoint: POST /api/v1/query/

    Accepts a natural language question and returns an LLM-generated answer.

    Request:
        POST /api/v1/query/
        {
            "query": "What is 2+2?",
            "session_id": "uuid (optional)"
        }

    Response (200 OK):
        {
            "answer": "2+2 equals 4",
            "session_id": "uuid",
            "request_id": "uuid",
            "fallback_used": false,
            "truncation_applied": false,
            "cost_usd": 0.000195,
            "latency_ms": 1200,
            "confidence": 0.99
        }

    Error responses:
        - 400: Invalid request format
        - 401: Missing or invalid authentication
        - 429: Rate limit exceeded
        - 500: Server error

    Access:
        - Requires JWT authentication token
        - Subject to per-user rate limiting (60 requests/hour)
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [AuthenticatedUserRateThrottle, AnonymousUserRateThrottle]

    def post(self, request):
        """
        Handle a query request.

        Args:
            request: HTTP request with user query in body.

        Returns:
            Response with LLM answer or error details.
        """
        # Validate request
        serializer = QueryRequestSerializer(data=request.data)
        if not serializer.is_valid():
            logger.warning(
                "Invalid query request from user %s: %s",
                request.user.username,
                serializer.errors,
            )
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        query = serializer.validated_data["query"]
        session_id = serializer.validated_data.get("session_id") or uuid.uuid4()
        request_id = uuid.uuid4()

        logger.info(
            "Query from user %s (session %s, request %s): %s",
            request.user.username,
            session_id,
            request_id,
            query[:100],  # Log first 100 chars
        )

        try:
            # Initialize gateway
            gateway = LLMGateway()

            # Prepare LLM input
            messages = [
                Message(role=Role.SYSTEM, content="You are a helpful assistant."),
                Message(role=Role.USER, content=query),
            ]

            # Get LLM config from settings with defaults
            from django.conf import settings
            model = getattr(settings, "LLM_DEFAULT_MODEL", "gpt-4o-mini")
            timeout = getattr(settings, "LLM_TIMEOUT", 30)
            config = LLMConfig(model=model, timeout_seconds=timeout, stream=False)

            # Call LLM (temporarily bypassing WorkflowRunner)
            response = gateway.complete(messages, config, query_text=query)

            # Calculate metrics
            cost_usd = response.usage.cost_usd("openai", model)
            fallback_used = response.provider != "openai"

            # Format response
            response_data = {
                "answer": response.content,
                "session_id": str(session_id),
                "request_id": str(request_id),
                "fallback_used": fallback_used,
                "truncation_applied": False,  # TODO: from WorkflowRunner
                "cost_usd": cost_usd,
                "latency_ms": 0,  # TODO: measure elapsed time
                "confidence": 1.0,  # TODO: from guardrails
            }

            # Validate response format
            response_serializer = QueryResponseSerializer(data=response_data)
            if not response_serializer.is_valid():
                logger.error(
                    "Invalid response format from gateway: %s", response_serializer.errors
                )
                return Response(
                    {"error": "Internal server error"},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            logger.info(
                "Query processed successfully (request %s, cost: $%.6f)",
                request_id,
                cost_usd,
            )

            return Response(response_serializer.validated_data, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(
                "Error processing query from user %s: %s",
                request.user.username,
                str(e),
                exc_info=True,
            )
            return Response(
                {"error": "Internal server error"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class SessionListView(APIView):
    """
    List user sessions: GET /api/v1/sessions/

    Returns all conversation sessions for the authenticated user.

    Response (200 OK):
        {
            "sessions": [
                {
                    "session_id": "uuid",
                    "created_at": "2025-01-15T10:30:00Z",
                    "updated_at": "2025-01-15T10:35:00Z",
                    "query_count": 5
                }
            ]
        }

    Access:
        - Requires JWT authentication token
        - Returns only sessions for the authenticated user (prevents IDOR)
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """
        List user's sessions.

        Args:
            request: HTTP request.

        Returns:
            Response with list of sessions.
        """
        logger.info("Session list requested by user %s", request.user.username)

        # TODO: Implement session retrieval from database
        # For now, return empty list as placeholder

        return Response(
            {"sessions": []},
            status=status.HTTP_200_OK,
        )
