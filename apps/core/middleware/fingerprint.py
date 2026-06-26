"""
Passive browser fingerprint oluşturur.
JS tarafından gelen ek sinyaller varsa X-FP-Data header'ından alır.
"""
import hashlib


_PASSIVE_HEADERS = [
    'HTTP_USER_AGENT',
    'HTTP_ACCEPT',
    'HTTP_ACCEPT_LANGUAGE',
    'HTTP_ACCEPT_ENCODING',
    'HTTP_CONNECTION',
    'HTTP_DNT',
]


class FingerprintMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.fingerprint = self._build(request)
        return self.get_response(request)

    # ── private ──────────────────────────────────────────────────────────────

    def _build(self, request) -> str:
        parts = [request.META.get(h, '') for h in _PASSIVE_HEADERS]

        # JS'ten gelen aktif fingerprint (canvas, WebGL vb.)
        js_fp = request.META.get('HTTP_X_FP_DATA', '')
        if js_fp:
            parts.append(js_fp)

        raw = '|'.join(parts)
        return hashlib.sha256(raw.encode()).hexdigest()[:32]
