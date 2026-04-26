"""
Authentication middleware for Django Channels WebSocket connections.

Extracts and validates JWT tokens from WebSocket query parameters.
"""

import logging

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser
from rest_framework_simplejwt.tokens import AccessToken
from rest_framework_simplejwt.exceptions import InvalidToken

logger = logging.getLogger(__name__)


class TokenAuthMiddleware(BaseMiddleware):
    """
    Middleware for JWT token authentication in WebSocket connections.

    Extracts JWT token from query parameters or Authorization header,
    validates it, and sets the user in the scope.

    Usage (in routing):
        from channels.routing import ProtocolTypeRouter, URLRouter
        from channels.auth import AuthMiddlewareStack
        from channels.db import database_sync_to_async
        from apps.api.middleware import TokenAuthMiddleware

        application = ProtocolTypeRouter({
            "websocket": TokenAuthMiddleware(
                URLRouter([
                    path("ws/stream/", QueryStreamConsumer.as_asgi()),
                ])
            ),
        })

    Token Sources (in priority order):
        1. Query parameter: ws://host/ws/stream/?token=<jwt>
        2. Authorization header: Authorization: Bearer <jwt>
    """

    async def __call__(self, scope, receive, send):
        """
        Process the WebSocket connection scope.

        Args:
            scope: ASGI scope dict.
            receive: ASGI receive callable.
            send: ASGI send callable.
        """
        # Extract token from query string
        query_string = scope.get("query_string", b"").decode()
        token_str = None

        # Try query parameter first
        for param in query_string.split("&"):
            if param.startswith("token="):
                token_str = param.split("=", 1)[1]
                break

        # Try Authorization header as fallback
        if not token_str:
            headers = dict(scope.get("headers", []))
            auth_header = headers.get(b"authorization", b"").decode()
            if auth_header.startswith("Bearer "):
                token_str = auth_header[7:]

        # Validate and decode token
        if token_str:
            try:
                token = AccessToken(token_str)
                scope["user"] = await self._get_user(token.get("user_id"))
                logger.debug("WebSocket user authenticated: %s", token.get("username"))
            except InvalidToken as e:
                logger.warning("Invalid WebSocket token: %s", str(e))
                scope["user"] = AnonymousUser()
        else:
            scope["user"] = AnonymousUser()

        return await super().__call__(scope, receive, send)

    @database_sync_to_async
    def _get_user(self, user_id: int):
        """
        Retrieve user from database.

        Args:
            user_id: User ID from JWT token.

        Returns:
            Django User object or AnonymousUser if not found.
        """
        from django.contrib.auth.models import User

        try:
            return User.objects.get(id=user_id)
        except User.DoesNotExist:
            logger.warning("User %d not found for WebSocket token", user_id)
            return AnonymousUser()
