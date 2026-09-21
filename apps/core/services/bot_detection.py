"""
Bot & Proxy Detection Service

Runs on the download page to score visitors before serving file info.
Does NOT make external API calls — lightweight header analysis only.
IPInfo / MaxMind integration can be added later by swapping _asn_lookup().

Risk score: 0–100. Thresholds:
  0–29  → clean
  30–59 → suspicious (flag but allow)
  60+   → likely bot/proxy
"""
import re

from apps.core.services.ipinfo import is_datacenter_ip as _ipinfo_datacenter


# ── Known bot UA patterns ────────────────────────────────────────────────────
_BOT_UA_PATTERNS = re.compile(
    r'(bot|crawler|spider|scraper|wget|curl|python-requests|python-urllib|'
    r'go-http-client|libwww|okhttp|scrapy|apache-httpclient|java/|'
    r'headlesschrome|phantomjs|selenium|puppeteer|playwright)',
    re.IGNORECASE,
)

# Headers that only appear when a proxy is in the chain
_PROXY_HEADERS = (
    'HTTP_VIA',
    'HTTP_X_FORWARDED_FOR',
    'HTTP_PROXY_AUTHORIZATION',
    'HTTP_PROXY_CONNECTION',
    'HTTP_X_REAL_IP',
    'HTTP_FORWARDED',
)

# Cloudflare sends this when CF identifies the IP type
_CF_IP_TYPE = 'HTTP_CF_IP_TYPE'         # values: residential | tor | proxy | datacenter | warp | vpn


class BotProxyDetectionService:

    def analyze(self, request) -> dict:
        """
        Analyse request signals.
        Returns {is_bot, is_proxy, risk_score, signals}.
        Never raises — must not break the download flow.
        """
        try:
            return self._run(request)
        except Exception:
            return {'is_bot': False, 'is_proxy': False, 'risk_score': 0, 'signals': []}

    def update_fingerprint(self, request, fingerprint) -> None:
        """
        Run analysis and persist result to DeviceFingerprint.
        Called from FilePublicInfoView on the download page.
        """
        if not fingerprint:
            return
        try:
            result = self.analyze(request)
            changed = (
                fingerprint.is_bot    != result['is_bot']   or
                fingerprint.is_proxy  != result['is_proxy'] or
                abs(fingerprint.risk_score - result['risk_score']) > 5
            )
            if changed:
                fingerprint.is_bot    = result['is_bot']
                fingerprint.is_proxy  = result['is_proxy']
                fingerprint.risk_score = result['risk_score']
                fingerprint.save(update_fields=['is_bot', 'is_proxy', 'risk_score'])
        except Exception:
            pass

    # ── private ─────────────────────────────────────────────────────────────

    def _run(self, request) -> dict:
        signals  = []
        score    = 0
        is_bot   = False
        is_proxy = False

        ua  = request.META.get('HTTP_USER_AGENT', '')
        meta = request.META

        # ── 1. User-Agent bot check ──────────────────────────────────────────
        if not ua:
            signals.append('missing_ua')
            score += 25
            is_bot = True
        elif _BOT_UA_PATTERNS.search(ua):
            signals.append('bot_ua')
            score += 35
            is_bot = True

        # ── 2. Missing browser fingerprint headers ───────────────────────────
        # Real browsers always send Accept-Language
        if not meta.get('HTTP_ACCEPT_LANGUAGE'):
            signals.append('missing_accept_language')
            score += 15

        # ── 3. Proxy header presence ─────────────────────────────────────────
        proxy_headers_found = [h for h in _PROXY_HEADERS if meta.get(h)]
        if proxy_headers_found:
            # Via header = explicit proxy
            if meta.get('HTTP_VIA'):
                signals.append('via_header')
                score += 20
                is_proxy = True

            # NOTE: an X-Forwarded-For *chain* is NOT a proxy signal here — every
            # request arrives via the Netlify → Render reverse proxy, so XFF
            # always has multiple hops. Flagging it made every visitor a "proxy".

            # Proxy-Connection header = transparent proxy
            if meta.get('HTTP_PROXY_CONNECTION'):
                signals.append('proxy_connection')
                score += 20
                is_proxy = True

        # ── 4. Cloudflare signals ────────────────────────────────────────────
        cf_type = meta.get(_CF_IP_TYPE, '').lower()
        if cf_type in ('tor', 'proxy', 'vpn', 'datacenter'):
            signals.append(f'cf_{cf_type}')
            score += 30
            is_proxy = True
        elif cf_type == 'warp':
            signals.append('cf_warp')
            score += 10

        # ── 5. IP intelligence (ip-api) on the REAL client IP ───────────────
        # Never REMOTE_ADDR — that's our reverse-proxy's datacenter IP, which
        # used to flag EVERY visitor as datacenter/proxy. ip-api returns accurate
        # proxy / hosting flags for the actual visitor. Cached per IP.
        from apps.core.services.geoip import lookup as _geo_lookup
        geo = _geo_lookup(getattr(request, 'client_ip', '') or meta.get('REMOTE_ADDR', ''))
        request.geo = geo  # reused by analytics event recording (no second lookup)
        if geo.get('proxy'):
            signals.append('ipapi_proxy')
            score += 30
            is_proxy = True
        if geo.get('hosting'):
            signals.append('ipapi_hosting')
            score += 20
            is_proxy = True

        score   = min(score, 100)
        is_bot  = is_bot  or score >= 60
        is_proxy = is_proxy or (score >= 40 and not is_bot)

        return {
            'is_bot':    is_bot,
            'is_proxy':  is_proxy,
            'risk_score': score,
            'signals':   signals,
        }

    @staticmethod
    def _is_datacenter_ip(ip: str) -> bool:
        return _ipinfo_datacenter(ip)


bot_detection_service = BotProxyDetectionService()
