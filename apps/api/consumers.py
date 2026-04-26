"""
Django Channels WebSocket consumer for streaming LLM responses.

Handles WebSocket connections for real-time token streaming.
"""

import asyncio
import json
import logging
import jwt
from typing import Optional
from uuid import uuid4

from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from rest_framework_simplejwt.tokens import AccessToken
from rest_framework_simplejwt.exceptions import InvalidToken

from apps.api.serializers import QueryRequestSerializer
from apps.gateway import LLMGateway, Message, Role, LLMConfig

logger = logging.getLogger(__name__)


class QueryStreamConsumer(AsyncWebsocketConsumer):
    """
    WebSocket consumer for streaming LLM responses token-by-token.

    Endpoint: ws://localhost:8000/ws/stream/?token=<jwt_token>

    Connection Flow:
        1. Client connects with JWT token in query params
        2. Token is validated; connection closed if invalid
        3. Client sends query: {"query": "..."}
        4. Server streams tokens: {"token": "..."} (one per line)
        5. On completion: {"done": true}

    Example (Python):
        import websockets
        import json
        import asyncio

        async def stream_query():
            uri = "ws://localhost:8000/ws/stream/?token=<jwt_token>"
            async with websockets.connect(uri) as websocket:
                # Send query
                await websocket.send(json.dumps({"query": "What is 2+2?"}))

                # Receive tokens
                async for message in websocket:
                    data = json.loads(message)
                    if data.get("done"):
                        break
                    token = data.get("token", "")
                    print(token, end="", flush=True)

        asyncio.run(stream_query())

    Security:
        - JWT token required; connection rejected (4001) if missing/invalid
        - Timeout: 20 seconds; hung connections auto-closed
    """

    STREAM_TIMEOUT_SECONDS = 20
    MESSAGE_BUFFER_SIZE = 50  # Keep last N messages in memory

    async def connect(self):
        """
        WebSocket connection handler.

        Authenticates the user via JWT token in query params.
        Closes with code 4001 if authentication fails.
        """
        # Extract JWT token from query params
        query_string = self.scope.get("query_string", b"").decode()
        token_param = None

        # Parse the query string
        for param in query_string.split("&"):
            if param.startswith("token="):
                token_param = param.split("=", 1)[1]
                break

        if not token_param:
            logger.warning("WebSocket connection rejected: no token in query params")
            await self.close(code=4001)
            return

        # Validate JWT token
        try:
            token = AccessToken(token_param)
            self.user_id = token.get("user_id")
            self.username = token.get("username", "unknown")
            logger.info("WebSocket user %s connected", self.username)
        except InvalidToken as e:
            logger.warning("WebSocket connection rejected: invalid token - %s", str(e))
            await self.close(code=4001)
            return

        await self.accept()
        self.gateway = LLMGateway()

    async def disconnect(self, close_code):
        """
        WebSocket disconnection handler.

        Args:
            close_code: WebSocket close code.
        """
        logger.info("WebSocket user %s disconnected (code: %d)", self.username, close_code)

    async def receive(self, text_data: str):
        """
        Receive and process incoming WebSocket messages.

        Expected message format:
            {"query": "What is 2+2?"}

        Args:
            text_data: JSON message from client.
        """
        try:
            # Parse incoming message
            data = json.loads(text_data)
            query = data.get("query", "").strip()

            if not query:
                await self.send(
                    text_data=json.dumps(
                        {"error": "Query cannot be empty"}
                    )
                )
                return

            logger.info("WebSocket query from %s: %s", self.username, query[:100])

            # Validate query
            serializer = QueryRequestSerializer(data={"query": query})
            if not serializer.is_valid():
                await self.send(
                    text_data=json.dumps(
                        {"error": "Invalid query: " + str(serializer.errors)}
                    )
                )
                return

            # Set up timeout task
            timeout_task = asyncio.create_task(
                asyncio.sleep(self.STREAM_TIMEOUT_SECONDS)
            )

            # Prepare LLM input
            messages = [
                Message(role=Role.SYSTEM, content="You are a helpful assistant."),
                Message(role=Role.USER, content=query),
            ]

            # Get LLM config
            model = getattr(settings, "LLM_DEFAULT_MODEL", "gpt-4o-mini")
            timeout = getattr(settings, "LLM_TIMEOUT", 30)
            config = LLMConfig(model=model, timeout_seconds=timeout, stream=True)

            # Stream tokens from LLM
            try:
                stream_task = asyncio.create_task(
                    self.gateway.stream(messages, config)
                )

                # Race between stream completion and timeout
                while True:
                    try:
                        # Get next token with timeout
                        token = await asyncio.wait_for(
                            stream_task.__anext__(),
                            timeout=1.0,
                        )
                        await self.send(
                            text_data=json.dumps({"token": token})
                        )
                    except StopAsyncIteration:
                        # Stream completed
                        logger.info("Stream completed for user %s", self.username)
                        await self.send(text_data=json.dumps({"done": True}))
                        break
                    except asyncio.TimeoutError:
                        # Check if overall timeout exceeded
                        if timeout_task.done():
                            logger.warning("Stream timeout for user %s", self.username)
                            await self.send(
                                text_data=json.dumps({
                                    "error": "Stream timeout"
                                })
                            )
                            break
                        # Continue waiting for next token
                        continue

            except Exception as e:
                logger.error("Stream error for user %s: %s", self.username, str(e))
                await self.send(
                    text_data=json.dumps({
                        "error": f"Stream error: {str(e)}"
                    })
                )
            finally:
                timeout_task.cancel()

        except json.JSONDecodeError:
            logger.warning("Invalid JSON from WebSocket: %s", text_data[:100])
            await self.send(
                text_data=json.dumps({"error": "Invalid JSON format"})
            )
        except Exception as e:
            logger.error("Unexpected WebSocket error for user %s: %s", self.username, str(e))
            await self.send(
                text_data=json.dumps({"error": "Internal server error"})
            )
