"""
API app package initializer.

Exports AppConfig for Django to discover the app.
"""

default_app_config = "apps.api.apps.ApiConfig"

__all__ = ["default_app_config"]
