from rest_framework.throttling import AnonRateThrottle as _AnonBase
from rest_framework.throttling import UserRateThrottle as _UserBase
from rest_framework.throttling import SimpleRateThrottle


class AnonRateThrottle(_AnonBase):
    scope = 'anon'


class UserRateThrottle(_UserBase):
    scope = 'user'


class AnonUploadThrottle(SimpleRateThrottle):
    """Günlük anonim upload limiti — IP + fingerprint bazlı."""
    scope = 'anon_upload'

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            return None   # Authenticated → bu throttle devreye girmesin

        fp = getattr(request, 'fingerprint', None)
        ident = fp or self.get_ident(request)
        return self.cache_format % {
            'scope': self.scope,
            'ident': ident,
        }


class UserUploadThrottle(SimpleRateThrottle):
    scope = 'user_upload'

    def get_cache_key(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return None
        return self.cache_format % {
            'scope': self.scope,
            'ident': request.user.pk,
        }


class AnonDownloadThrottle(SimpleRateThrottle):
    scope = 'anon_download'

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            return None
        fp = getattr(request, 'fingerprint', None)
        ident = fp or self.get_ident(request)
        return self.cache_format % {
            'scope': self.scope,
            'ident': ident,
        }
