"""
Her request'e temel bağlamı (IP, User-Agent parse) ekler.
Sonraki middleware'ler bu bilgilere güvenebilir.
"""
import user_agents


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.client_ip  = self._get_ip(request)
        request.user_agent = user_agents.parse(
            request.META.get('HTTP_USER_AGENT', '')
        )
        return self.get_response(request)

    # ── helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _get_ip(request) -> str:
        """Proxy arkasında gerçek IP'yi al."""
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
        if forwarded:
            return forwarded.split(',')[0].strip()
        return request.META.get('REMOTE_ADDR', '')
