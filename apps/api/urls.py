"""
URL patterns for the API module.

Routes for query endpoints and session management.
"""

from django.urls import path
from apps.api.views import QueryView, SessionListView

app_name = "api"

urlpatterns = [
    # Query endpoint
    path("query/", QueryView.as_view(), name="query"),
    # Session management
    path("sessions/", SessionListView.as_view(), name="sessions"),
]
