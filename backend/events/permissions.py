import hmac

from django.conf import settings
from rest_framework.permissions import BasePermission


class IsSensor(BasePermission):
    """Allow the request only if it carries the shared sensor key in X-Sensor-Key."""

    message = "Missing or invalid sensor key."

    def has_permission(self, request, view):
        expected = settings.SENSOR_API_KEY
        if not expected:  # unset key must deny everything, never match an empty header
            return False
        provided = request.headers.get("X-Sensor-Key", "")
        # compare_digest runs in constant time, so response timing leaks nothing.
        # Compare bytes: it raises TypeError on non-ASCII str.
        return hmac.compare_digest(provided.encode(), expected.encode())
