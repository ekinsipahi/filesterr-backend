"""
IP geolocation + proxy/hosting detection via ip-api.com (free, no key, 45 req/min).

Ported from Linksterr's gateway. Cached per IP so we never pay the latency or
hit the rate limit twice for the same visitor. Never raises — returns a safe
empty result on any failure.
"""
import ipaddress
import json
import logging
import urllib.request

from django.core.cache import cache

logger = logging.getLogger(__name__)

_URL = (
    'http://ip-api.com/json/{ip}'
    '?fields=status,countryCode,country,city,isp,org,mobile,proxy,hosting,query'
)
_TTL = 60 * 60 * 24 * 7  # cache each IP for a week

_EMPTY = {
    'country_code': None, 'country_name': None, 'city': None,
    'isp': None, 'proxy': False, 'hosting': False, 'mobile': False,
}


def _is_public_ip(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def lookup(ip: str) -> dict:
    """Geo + proxy/hosting for a public IP. Cached; safe on failure."""
    if not ip or not _is_public_ip(ip):
        return dict(_EMPTY)

    key = f'geoip:{ip}'
    cached = cache.get(key)
    if cached is not None:
        return cached

    result = dict(_EMPTY)
    try:
        req = urllib.request.Request(_URL.format(ip=ip), headers={'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=2) as r:
            data = json.loads(r.read())
        if data.get('status') == 'success':
            result = {
                'country_code': ((data.get('countryCode') or '')[:2].upper() or None),
                'country_name': data.get('country') or None,
                'city':         data.get('city') or None,
                'isp':          data.get('isp') or None,
                'proxy':        bool(data.get('proxy')),
                'hosting':      bool(data.get('hosting')),
                'mobile':       bool(data.get('mobile')),
            }
    except Exception as e:
        logger.warning('geoip lookup failed for %s: %s', ip, e)

    cache.set(key, result, _TTL)
    return result


def classify(geo: dict) -> dict:
    """Derive {is_vpn, connection_type} from an ip-api result (ported logic)."""
    proxy   = bool(geo.get('proxy'))
    hosting = bool(geo.get('hosting'))
    mobile  = bool(geo.get('mobile'))
    is_vpn  = proxy and not hosting                 # flagged but not a datacenter
    conn = (
        'mobile'      if mobile else
        'vpn'         if is_vpn else
        'datacenter'  if hosting else
        'proxy'       if proxy else
        'residential' if geo.get('country_code') else
        'unknown'
    )
    return {'is_vpn': is_vpn, 'connection_type': conn}
