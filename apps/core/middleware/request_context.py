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
        """
        Real client IP behind the Netlify → Render proxy chain.

        Netlify forwards the original visitor IP in X-Nf-Client-Connection-Ip
        even through its /api proxy — REMOTE_ADDR / the last X-Forwarded-For hop
        is just the datacenter. Prefer the dedicated real-client headers, then
        the first PUBLIC X-Forwarded-For entry.
        """
        import ipaddress
        m = request.META

        # Priority = OUTERMOST proxy's real-client header first. Cloudflare (if it
        # fronts the domain) is outermost, so CF-Connecting-IP is the true visitor
        # — X-Nf-Client-Connection-Ip would just be Cloudflare's edge IP.
        for h in ('HTTP_CF_CONNECTING_IP', 'HTTP_TRUE_CLIENT_IP',
                  'HTTP_X_NF_CLIENT_CONNECTION_IP', 'HTTP_X_REAL_IP'):
            v = (m.get(h) or '').split(',')[0].strip()
            if v:
                return v

        xff = m.get('HTTP_X_FORWARDED_FOR', '') or ''
        for part in xff.split(','):
            ip = part.strip()
            if not ip:
                continue
            try:
                if ipaddress.ip_address(ip).is_global:
                    return ip
            except ValueError:
                continue

        return xff.split(',')[0].strip() or m.get('REMOTE_ADDR', '')
