"""
IPInfo datacenter/hosting ASN lookup.
Cached in Django cache (Redis in prod) for 24 h to avoid hammering the API.
Returns False on any error — never blocks legitimate users due to lookup failure.
"""
import logging

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

_CACHE_TTL = 86_400  # 24 hours

# Lowercase org/ASN substrings that indicate datacenter/hosting
_DATACENTER_ORGS = frozenset([
    'amazon', 'aws', 'google', 'microsoft', 'azure', 'alibaba', 'tencent',
    'digitalocean', 'linode', 'akamai',  # Akamai acquired Linode
    'vultr', 'ovh', 'hetzner', 'scaleway', 'leaseweb', 'rackspace',
    'cloudflare', 'fastly', 'cdn77', 'datacamp', 'choopa',
    'serverius', 'combahton', 'quadranet', 'hostinger', 'contabo',
    'equinix', 'zayo', 'cogent', 'level 3', 'lumen', 'hurricane electric',
    'datalink', 'ipxo', 'privado', 'm247', 'sharktech',
])


def is_datacenter_ip(ip: str) -> bool:
    """
    Return True if the IP belongs to a known datacenter / hosting ASN.
    Uses IPInfo API (IPINFO_TOKEN env var). Falls back to False if token
    is not set or if the request fails.
    """
    if not ip or ip in ('127.0.0.1', '::1'):
        return False

    token = getattr(settings, 'IPINFO_TOKEN', '')
    if not token:
        return False

    cache_key = f'ipinfo:dc:{ip}'
    cached = cache.get(cache_key)
    if cached is not None:
        return bool(cached)

    try:
        resp = requests.get(
            f'https://ipinfo.io/{ip}/json',
            params={'token': token},
            timeout=2,
        )
        if resp.status_code != 200:
            return False

        data = resp.json()
        org      = (data.get('org', '') or '').lower()
        hostname = (data.get('hostname', '') or '').lower()
        combined = f'{org} {hostname}'

        result = any(kw in combined for kw in _DATACENTER_ORGS)
        cache.set(cache_key, result, timeout=_CACHE_TTL)
        return result

    except Exception:
        logger.debug('IPInfo lookup failed for %s', ip)
        return False
