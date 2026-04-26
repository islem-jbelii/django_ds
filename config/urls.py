"""
Root URL configuration for QueryForge.

Routes HTTP requests to the appropriate apps.
WebSocket routing is configured in asgi.py.
"""

from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    # Django admin
    path("admin/", admin.site.urls),
    # API endpoints (v1)
    path("api/v1/", include("apps.api.urls")),
]
