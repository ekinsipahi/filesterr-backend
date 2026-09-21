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

        # The ORIGINAL visitor is the LEFTMOST X-Forwarded-For entry. Through the
        # Cloudflare → Netlify (its own CF + AWS) → Render chain, CF-Connecting-IP,
        # True-Client-IP and X-Nf-Client-Connection-Ip all resolve to an
        # intermediate proxy (Netlify's Frankfurt egress) — verified: they gave a
        # German AWS IP while XFF[0] was the real Turkcell IP. So trust the first
        # PUBLIC X-Forwarded-For hop.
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

        # Fallbacks for direct hits (no XFF): dedicated headers, then REMOTE_ADDR.
        for h in ('HTTP_CF_CONNECTING_IP', 'HTTP_TRUE_CLIENT_IP',
                  'HTTP_X_NF_CLIENT_CONNECTION_IP', 'HTTP_X_REAL_IP'):
            v = (m.get(h) or '').split(',')[0].strip()
            if v:
                return v

        return xff.split(',')[0].strip() or m.get('REMOTE_ADDR', '')
