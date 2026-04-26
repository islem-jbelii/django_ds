"""
REST API views for QueryForge.

Defines endpoints for querying the LLM system.
Uses the full WorkflowRunner pipeline:
  Request -> Guardrails (input) -> Prompts -> Budget -> Gateway (LLM) ->
  Guardrails (output) -> Instrumentation -> Response
"""

import logging
import uuid

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.serializers import QueryRequestSerializer, QueryResponseSerializer
from apps.api.throttling import AuthenticatedUserRateThrottle, AnonymousUserRateThrottle
from apps.orchestration.runner import WorkflowRunner

logger = logging.getLogger(__name__)


class QueryView(APIView):
    """
    Main query endpoint: POST /api/v1/query/

    Accepts a natural language question, runs it through the full
    orchestration pipeline (guardrails -> prompts -> LLM gateway ->
    output validation -> instrumentation), and returns a structured answer.

    Request:
        POST /api/v1/query/
        {
            "query": "What is Django?",
            "session_id": "uuid (optional)",
            "workflow": "default|safe|math (optional)"
        }

    Response (200 OK):
        {
            "answer": "Django is a web framework...",
            "request_id": "uuid",
            "session_id": "uuid",
            "fallback_used": false,
            "truncation_applied": false,
            "tool_calls_made": ["calculator"],
            "cost_usd": 0.000195,
            "latency_ms": 1200,
            "confidence": 0.95,
            "provider_used": "openai"
        }

    Error responses:
        - 400: Invalid request format or blocked by guardrails
        - 401: Missing or invalid authentication
        - 429: Rate limit exceeded
        - 500: Server error
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [AuthenticatedUserRateThrottle, AnonymousUserRateThrottle]

    def post(self, request):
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
        workflow_name = serializer.validated_data.get("workflow", "default")

        logger.info(
            "Query from user %s (session %s, workflow %s): %s",
            request.user.username,
            session_id,
            workflow_name,
            query[:100],
        )

        try:
            runner = WorkflowRunner(workflow_name=workflow_name)
            result = runner.run(query=query, user=request.user)

            if result.blocked:
                return Response(
                    {
                        "error": "Request blocked by guardrails",
                        "reason": result.block_reason,
                        "request_id": str(result.request_id),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            response_data = {
                "answer": result.answer,
                "request_id": str(result.request_id),
                "session_id": str(session_id),
                "fallback_used": result.fallback_used,
                "truncation_applied": result.truncation_applied,
                "tool_calls_made": result.tool_calls_made,
                "cost_usd": float(result.cost_usd),
                "latency_ms": result.latency_ms,
                "confidence": result.confidence,
                "provider_used": result.provider_used,
            }

            response_serializer = QueryResponseSerializer(data=response_data)
            if not response_serializer.is_valid():
                logger.error(
                    "Invalid response format: %s", response_serializer.errors
                )
                return Response(
                    {"error": "Internal server error"},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            logger.info(
                "Query processed (request %s, cost: $%.6f, latency: %dms)",
                result.request_id,
                float(result.cost_usd),
                result.latency_ms,
            )

            return Response(response_serializer.validated_data, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(
                "Error processing query from user %s: %s",
                request.user.username,
                str(e),
                exc_info=True,
            )
            error_msg = str(e).lower()
            if "api key" in error_msg or "authentication" in error_msg or "401" in error_msg:
                return Response(
                    {
                        "error": "LLM provider authentication failed",
                        "detail": "Invalid or missing API key. Check OPENAI_API_KEY and ANTHROPIC_API_KEY in your .env file.",
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            return Response(
                {"error": "Internal server error", "detail": str(e)},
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
