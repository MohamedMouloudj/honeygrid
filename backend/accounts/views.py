from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.throttling import ScopedRateThrottle


class LimitedObtainAuthToken(ObtainAuthToken):
    """POST username and password, get an API token.

    DRF's stock view has no throttling, which makes it a free password-guessing
    endpoint. The "login" scope (10/minute per client IP) is set in settings.
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"
