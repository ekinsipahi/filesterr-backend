"""
Ad API endpoints.

GET  /api/v1/ads/zone/?slot=<slot>   — select winning network for slot
POST /api/v1/ads/reward/             — manual CPM callback (optional)
"""
import re

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ads.service import ad_service

_UA_MOBILE  = re.compile(r'(android|iphone|ipod|blackberry|windows phone)', re.I)
_UA_TABLET  = re.compile(r'(ipad|tablet|kindle|playbook|silk)', re.I)
_BOT_UA     = re.compile(
    r'(googlebot|bingbot|slurp|duckduckbot|baiduspider|yandexbot|facebookexternalhit|'
    r'twitterbot|rogerbot|linkedinbot|embedly|quora|showyoubot|outbrain|pinterest|'
    r'slackbot|vkshare|w3c_validator|whatsapp)',
    re.I,
)

VALID_SLOTS = {
    'popunder', 'inpage_push',
    'banner_728x90', 'banner_300x250', 'banner_mobile',
    'native',
}


def _parse_context(request) -> dict:
    ua      = request.META.get('HTTP_USER_AGENT', '')
    # Cloudflare sets CF-IPCountry; fall back to X-Country or XX
    geo     = (
        request.META.get('HTTP_CF_IPCOUNTRY')
        or request.META.get('HTTP_X_COUNTRY', 'XX')
    ).upper()[:2]

    if _UA_TABLET.search(ua):
        device = 'tablet'
    elif _UA_MOBILE.search(ua):
        device = 'mobile'
    else:
        device = 'desktop'

    return {
        'geo':    geo,
        'device': device,
        'ua':     ua,
        'is_bot': bool(_BOT_UA.search(ua)),
    }


class AdZoneView(APIView):
    """
    GET /api/v1/ads/zone/?slot=popunder

    Returns zone config for client-side rendering.
    Creates an AdImpression record for later CPM attribution.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        slot = request.query_params.get('slot', '')
        if slot not in VALID_SLOTS:
            return Response(
                {'error': 'invalid slot'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        context = _parse_context(request)
        tag     = ad_service.select_zone(slot=slot, context=context)

        if tag is None:
            return Response({'ad': None})

        return Response({'ad': tag.to_dict()})


class AdRewardView(APIView):
    """
    POST /api/v1/ads/reward/
    Body: { impression_id, cpm_usd, filled }

    Optional manual callback — stats puller handles this automatically,
    but frontend can also call this if network provides client-side revenue data.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        impression_id = request.data.get('impression_id')
        if not impression_id:
            return Response(
                {'error': 'impression_id required'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cpm_usd = request.data.get('cpm_usd')
        filled  = bool(request.data.get('filled', False))

        ad_service.record_reward(
            impression_id=impression_id,
            cpm_usd=float(cpm_usd) if cpm_usd is not None else None,
            filled=filled,
        )
        return Response({'ok': True})
