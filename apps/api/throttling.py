"""
Custom rate limiting (throttling) classes for DRF.

Implements Redis-backed per-user and per-IP rate limits.
"""

import logging
from rest_framework.throttling import UserRateThrottle, AnonRateThrottle

logger = logging.getLogger(__name__)


class AuthenticatedUserRateThrottle(UserRateThrottle):
    """
    Rate limit for authenticated users.

    Limits requests per user per hour using Redis backend.
    Rate is configured in Django settings via REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'].

    Configuration (in settings.py):
        REST_FRAMEWORK = {
            'DEFAULT_THROTTLE_RATES': {
                'user': '60/hour',  # 60 requests per hour
            }
        }
    """

    scope = "user"

    def throttle_success(self):
        """
        Log successful requests (for analytics).

        Note: DRF calls `throttle_success()` without request/view arguments, so
        logging uses the computed cache key instead of the request object.

        Returns:
            True if request is allowed.
        """
        result = super().throttle_success()
        if result:
            logger.debug(
                "Request allowed (throttle: %s, key=%s)",
                self.scope,
                getattr(self, "key", None),
            )
        return result

    def throttle_failure(self):
        """
        Log throttled requests (for monitoring).

        Returns:
            The DRF throttle failure response.
        """
        logger.warning(
            "Rate limited (scope: %s, key=%s)",
            self.scope,
            getattr(self, "key", None),
        )
        return super().throttle_failure()


class AnonymousUserRateThrottle(AnonRateThrottle):
    """
    Rate limit for unauthenticated (anonymous) users.

    Limits requests per IP address per hour using Redis backend.
    Stricter than authenticated user limits.

    Configuration (in settings.py):
        REST_FRAMEWORK = {
            'DEFAULT_THROTTLE_RATES': {
                'anon': '10/hour',  # 10 requests per hour per IP
            }
        }
    """

    scope = "anon"

    def throttle_failure(self):
        """
        Log throttled anonymous requests.

        Returns:
            The DRF throttle failure response (429 Too Many Requests).
        """
        logger.warning(
            "Anonymous request rate limited (scope: %s, key=%s)",
            self.scope,
            getattr(self, "key", None),
        )
        return super().throttle_failure()
