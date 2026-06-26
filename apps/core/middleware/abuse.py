"""
Abuse prevention — skorlama tabanlı.
Upload/download endpoint'lerinde devreye girer.
"""
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse

from apps.core.services.ipinfo import is_datacenter_ip as _ipinfo_datacenter


_ABUSE = settings.ABUSE
_BLOCK = _ABUSE['block_threshold']
_SUSPICIOUS = _ABUSE['suspicious_threshold']

_PROTECTED_PREFIXES = ('/api/v1/files/upload', '/api/v1/files/download')


class AbusePreventionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not self._is_protected(request):
            return self.get_response(request)

        if request.user and getattr(request.user, 'is_authenticated', False):
            # Authenticated kullanıcılara bu middleware dokunmaz.
            return self.get_response(request)

        score = self._score(request)
        request.abuse_score = score

        if score >= _BLOCK:
            return JsonResponse(
                {'error': {'code': 'blocked', 'message': 'Request blocked.'}},
                status=403,
            )

        if score >= _SUSPICIOUS:
            # Şimdilik sadece header ekle; ileride captcha yönlendirmesi buraya
            request.requires_captcha = True

        return self.get_response(request)

    # ── helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _is_protected(request) -> bool:
        return any(request.path.startswith(p) for p in _PROTECTED_PREFIXES)

    def _score(self, request) -> int:
        score = 0
        scores = _ABUSE['scores']
        ua = request.user_agent

        if ua.is_bot or self._is_bad_ua(request):
            score += scores['bad_user_agent']

        if self._is_datacenter_ip(request.client_ip):
            score += scores['datacenter_ip']

        if self._is_flood(request):
            score += scores['flood_speed']

        return score

    @staticmethod
    def _is_bad_ua(request) -> bool:
        raw_ua = request.META.get('HTTP_USER_AGENT', '').lower()
        return any(
            raw_ua.startswith(prefix)
            for prefix in _ABUSE['blocked_ua_prefixes']
        )

    @staticmethod
    def _is_datacenter_ip(ip: str) -> bool:
        return _ipinfo_datacenter(ip)

    @staticmethod
    def _is_flood(request) -> bool:
        """Son 10 saniyede aynı IP'den 20+ istek geldi mi?"""
        key   = f'flood:{request.client_ip}'
        count = cache.get_or_set(key, 0, timeout=10)
        cache.incr(key)
        return count > 20
