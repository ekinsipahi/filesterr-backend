from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError


class OptionalJWTAuthentication(JWTAuthentication):
    """
    Like JWTAuthentication but silently falls back to anonymous when the
    token is missing, invalid, or expired — instead of raising 401.

    Use on AllowAny endpoints (upload, public file info) so that users
    with a stale token in localStorage are still served as anonymous,
    rather than getting a hard 401.

    On protected endpoints (IsAuthenticated) the view will still return
    401/403 correctly because request.user remains AnonymousUser.
    """

    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except (InvalidToken, TokenError):
            return None
