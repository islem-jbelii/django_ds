"""
ASGI configuration for QueryForge with Django Channels support.

Handles both HTTP requests (via Django) and WebSocket connections (via Channels).
"""

import os
import django

from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.auth import AuthMiddlewareStack
from django.urls import path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")
django.setup()

from apps.api.consumers import QueryStreamConsumer
from apps.api.middleware import TokenAuthMiddleware

# HTTP application
http_asgi = get_asgi_application()

# WebSocket routes
websocket_urlpatterns = [
    path("ws/stream/", QueryStreamConsumer.as_asgi()),
]

# Main application
application = ProtocolTypeRouter({
    # HTTP requests go to Django
    "http": http_asgi,
    # WebSocket requests are authenticated and routed to consumers
    "websocket": TokenAuthMiddleware(
        URLRouter(websocket_urlpatterns)
    ),
})
