"""
Celery tasks for the ads app.

  decay_bandit_params  — daily: soften old alpha/beta so bandit adapts
  pull_ad_stats        — hourly: fetch CPM from each network's stats API
                         and retroactively update AdImpression rewards
"""
import logging
from datetime import date, timedelta, timezone as dt_tz

import requests
from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .bandit import sampler
from .models import AdImpression, AdNetwork

logger = logging.getLogger(__name__)


# ── Decay ─────────────────────────────────────────────────────────────────────

@shared_task
def decay_bandit_params():
    """Run daily. Softens historical alpha/beta so bandit follows new trends."""
    sampler.decay_all()


# ── Stats pullers ─────────────────────────────────────────────────────────────

@shared_task
def pull_ad_stats():
    """
    Run every hour via Celery Beat.
    Pulls yesterday's CPM stats from each active network and updates
    AdImpression records that still have cpm=NULL.

    Strategy:
      1. For each network, fetch per-zone CPM for yesterday
      2. Find all AdImpression rows for that network created yesterday
         that don't have a CPM yet
      3. Assign the zone's CPM to those impressions
      4. Trigger bandit reward updates
    """
    yesterday  = date.today() - timedelta(days=1)
    date_str   = yesterday.isoformat()

    pullers = {
        'adsterra':   _pull_adsterra,
        'hilltopads': _pull_hilltopads,
        'exoclick':   _pull_exoclick,
        'adcash':     _pull_adcash,
        # 'monetag': _pull_monetag,  # enable when monetag API key is ready
        # 'admaven': _pull_admaven,  # enable after verification
    }

    for network_name, puller_fn in pullers.items():
        try:
            zone_cpms = puller_fn(date_str)  # {zone_id: cpm_usd}
            if not zone_cpms:
                continue
            _apply_cpms(network_name, zone_cpms, yesterday)
        except Exception:
            logger.exception('Stats pull failed for %s', network_name)


def _apply_cpms(network_name: str, zone_cpms: dict[str, float], day: date):
    """Write CPM values back to AdImpression rows and update bandit stats."""
    from collections import defaultdict
    from django.core.cache import cache
    from django.db.models import F, Value
    from django.db.models.functions import Greatest

    try:
        network = AdNetwork.objects.get(name=network_name)
    except AdNetwork.DoesNotExist:
        return

    from .networks import AD_ZONES
    from .bandit import _THRESH, _record_strategy_reward
    from .models import AdNetworkStats

    # slot → cpm lookup (skip slots with no matching CPM data)
    slot_to_cpm = {
        slot: zone_cpms[cfg['zone_id']]
        for slot, cfg in AD_ZONES.get(network_name, {}).items()
        if cfg.get('zone_id') in zone_cpms
    }
    if not slot_to_cpm:
        return

    start = timezone.datetime.combine(day, timezone.datetime.min.time(), tzinfo=dt_tz.utc)
    end   = start + timedelta(days=1)

    imps = list(AdImpression.objects.filter(
        network=network,
        slot__in=slot_to_cpm.keys(),
        created_at__gte=start,
        created_at__lt=end,
        cpm__isnull=True,
    ).values('id', 'slot', 'segment', 'strategy'))

    if not imps:
        return

    # ── 1. Bulk-update AdImpression (one UPDATE per unique CPM value) ─────────
    cpm_buckets: dict = defaultdict(list)
    for imp in imps:
        cpm = slot_to_cpm[imp['slot']]
        cpm_buckets[(cpm, cpm > 0)].append(imp['id'])

    with transaction.atomic():
        for (cpm, filled), ids in cpm_buckets.items():
            AdImpression.objects.filter(pk__in=ids).update(cpm=cpm, filled=filled)

    # ── 2. Aggregate bandit rewards by (segment, strategy) ───────────────────
    # One get_or_create + one F-expression UPDATE per (network, segment) instead
    # of N * (SELECT + UPDATE) per impression row.
    seg_delta: dict = defaultdict(lambda: {
        'alpha': 0.0, 'beta': 0.0, 'imps': 0, 'rev': 0.0, 'strategy': None,
    })
    for imp in imps:
        cpm     = slot_to_cpm[imp['slot']]
        success = cpm > 0 and cpm >= _THRESH
        reward  = cpm / _THRESH if success else 0.0
        key     = (imp['segment'], imp['strategy'] or '')
        d       = seg_delta[key]
        d['imps'] += 1
        d['rev']  += reward * _THRESH
        d['alpha'] += reward if success else 0.0
        d['beta']  += 0.0   if success else 1.0
        d['strategy'] = imp['strategy']

    for (segment, _), delta in seg_delta.items():
        AdNetworkStats.objects.get_or_create(
            network=network, segment=segment,
            defaults={'alpha': 1.0, 'beta': 1.0},
        )
        AdNetworkStats.objects.filter(network=network, segment=segment).update(
            alpha=Greatest(F('alpha') + Value(delta['alpha']), Value(1.0)),
            beta=Greatest(F('beta')  + Value(delta['beta']),  Value(1.0)),
            impressions=F('impressions') + delta['imps'],
            total_revenue=F('total_revenue') + delta['rev'],
        )
        cache.delete(f'bandit:params:{network.pk}:{segment}')

        strat = delta['strategy']
        if strat and delta['rev'] > 0:
            avg_cpm = delta['rev'] / delta['imps']
            _record_strategy_reward(strat, segment, avg_cpm)


# ── Per-network pullers ───────────────────────────────────────────────────────

def _pull_adsterra(date_str: str) -> dict[str, float]:
    """
    Adsterra Publisher Stats API.
    Base: https://api3.adsterratools.com/publisher
    Auth: X-API-Key header
    Group by placement to get per-placement CPM.
    Returns {placement_id: cpm_usd}
    """
    api_key = getattr(settings, 'AD_STATS_ADSTERRA_KEY', '')
    if not api_key:
        return {}

    resp = requests.get(
        'https://api3.adsterratools.com/publisher/stats.json',
        headers={'X-API-Key': api_key},
        params={
            'start_date':  date_str,
            'finish_date': date_str,
            'group_by':    'placement',
        },
        timeout=15,
    )
    resp.raise_for_status()
    rows = resp.json().get('items', [])

    result = {}
    for row in rows:
        placement_id = str(row.get('placement', ''))
        cpm  = row.get('cpm')
        imps = int(row.get('impression', 0) or 0)
        if placement_id and cpm is not None and imps > 0:
            try:
                result[placement_id] = float(cpm)
            except (TypeError, ValueError):
                pass
    return result


_ADCASH_TOKEN_CACHE_KEY = 'adcash:jwt_token'
_ADCASH_TOKEN_TTL       = 14 * 60  # 14 min (token valid for 15)


def _adcash_token() -> str | None:
    """
    Fetch (or return cached) Adcash JWT.
    Auth: POST /v1/auth  username+password → token (valid 15 min)
    """
    from django.core.cache import cache

    cached = cache.get(_ADCASH_TOKEN_CACHE_KEY)
    if cached:
        return cached

    username = getattr(settings, 'AD_STATS_ADCASH_USERNAME', '')
    password = getattr(settings, 'AD_STATS_ADCASH_PASSWORD', '')
    if not username or not password:
        return None

    resp = requests.post(
        'https://api.myadcash.com/api/v1/auth',
        data={'username': username, 'password': password},
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        timeout=15,
    )
    resp.raise_for_status()
    token = resp.json().get('token', '')
    if token:
        cache.set(_ADCASH_TOKEN_CACHE_KEY, token, timeout=_ADCASH_TOKEN_TTL)
    return token or None


def _pull_adcash(date_str: str) -> dict[str, float]:
    """
    Adcash Publisher Reporting API.
    Base: https://api.myadcash.com/api
    Auth: username/password → JWT (15 min TTL)
    Endpoint: GET /v1/publishers/{publisher_id}/statistics/publisher-report
    group_by=zone (default) → row per zone with imps_ecpm field

    Returns {zone_id: cpm_usd}
    """
    publisher_id = getattr(settings, 'AD_STATS_ADCASH_PUBLISHER_ID', '')
    if not publisher_id:
        return {}

    token = _adcash_token()
    if not token:
        return {}

    resp = requests.get(
        f'https://api.myadcash.com/api/v1/publishers/{publisher_id}/statistics/publisher-report',
        headers={
            'Authorization': f'Bearer {token}',
            'Accept': 'application/json',
        },
        params={
            'start_date': date_str,
            'end_date':   date_str,
            # group_by=zone is the default — returns one row per zone
        },
        timeout=15,
    )

    # Token may have expired — retry once with a fresh one
    if resp.status_code == 401:
        from django.core.cache import cache
        cache.delete(_ADCASH_TOKEN_CACHE_KEY)
        token = _adcash_token()
        if not token:
            return {}
        resp = requests.get(
            f'https://api.myadcash.com/api/v1/publishers/{publisher_id}/statistics/publisher-report',
            headers={'Authorization': f'Bearer {token}', 'Accept': 'application/json'},
            params={'start_date': date_str, 'end_date': date_str},
            timeout=15,
        )

    resp.raise_for_status()
    rows = resp.json() if isinstance(resp.json(), list) else resp.json().get('data', [])

    result = {}
    for row in rows:
        # API returns zone as integer ID; zone_id in our config is a string
        zone_id  = str(row.get('zone', ''))
        ecpm     = row.get('imps_ecpm')   # already eCPM (USD per 1000 imps)
        if zone_id and ecpm is not None:
            try:
                result[zone_id] = float(ecpm)
            except (TypeError, ValueError):
                pass
    return result


def _pull_exoclick(date_str: str) -> dict[str, float]:
    """
    ExoClick Publisher Stats API v2.
    Docs: https://docs.exoclick.com/docs/developer-api/
    Auth: API Token as Bearer (from My Profile → API Tokens)
    Returns {zone_id: cpm_usd}
    """
    api_key = getattr(settings, 'AD_STATS_EXOCLICK_KEY', '')
    if not api_key:
        return {}

    resp = requests.get(
        'https://api.exoclick.com/v2/statistics/publisher',
        headers={
            'Authorization': f'Bearer {api_key}',
            'Accept':        'application/json',
        },
        params={
            'date-from':   date_str,
            'date-to':     date_str,
            'group-by[]':  'zone',
        },
        timeout=15,
    )
    if resp.status_code == 404:
        logger.warning('ExoClick stats API returned 404 — check endpoint or API key')
        return {}
    resp.raise_for_status()
    data = resp.json()

    result = {}
    rows = data.get('result', data if isinstance(data, list) else [])
    for row in rows:
        # ExoClick v2 uses 'idzone'; fallback keys for resilience
        zone_id = str(
            row.get('idzone') or row.get('zone_id') or row.get('id_zone') or ''
        )
        # 'ecpm' is eCPM in USD; some responses use 'cpm'
        ecpm = row.get('ecpm') or row.get('cpm') or row.get('e_cpm')
        if zone_id and ecpm is not None:
            try:
                result[zone_id] = float(ecpm)
            except (TypeError, ValueError):
                pass
    return result


def _pull_hilltopads(date_str: str) -> dict[str, float]:
    """
    HillTopAds Publisher Stats API.
    GET https://api.hilltopads.com/publisher/listStats?key=...&date=...&group=zoneId
    Auth: key query param.
    Response: {"result": [...rows...]} — result is a list, no status field.
    Returns {zone_id: cpm_usd}
    """
    api_key = getattr(settings, 'AD_STATS_HILLTOPADS_KEY', '')
    if not api_key:
        return {}

    resp = requests.get(
        'https://api.hilltopads.com/publisher/listStats',
        params={
            'key':   api_key,
            'date':  date_str,
            'group': 'zoneId',
        },
        timeout=15,
    )
    resp.raise_for_status()
    if not resp.text.strip():
        logger.warning('HillTopAds returned empty response for %s', date_str)
        return {}
    data = resp.json()
    # API returns {"result": [...]} — no status field
    if isinstance(data, dict) and 'error' in data:
        logger.warning('HillTopAds stats error: %s', data.get('error', ''))
        return {}

    result      = {}
    result_data = data.get('result', {})

    # API may return a list of rows or a dict keyed by zone_id
    if isinstance(result_data, list):
        for row in result_data:
            zone_id = str(row.get('zoneId') or row.get('zone_id') or row.get('id', ''))
            cpm     = row.get('cpm') or row.get('eCpm') or row.get('ecpm')
            if zone_id and cpm is not None:
                try:
                    result[zone_id] = float(cpm)
                except (TypeError, ValueError):
                    pass
    else:
        for zone_id, stats in result_data.items():
            # stats may be a dict or a list of dicts
            if isinstance(stats, list):
                stats = stats[0] if stats else {}
            if not isinstance(stats, dict):
                continue
            cpm = stats.get('cpm')
            if cpm is not None:
                try:
                    result[str(zone_id)] = float(cpm)
                except (TypeError, ValueError):
                    pass
    return result


def _pull_monetag(date_str: str) -> dict[str, float]:
    """
    Monetag Publisher Stats API.
    Docs: https://monetag.com/api/
    Returns {zone_id: cpm_usd}
    """
    api_key = getattr(settings, 'AD_STATS_MONETAG_KEY', '')
    if not api_key:
        return {}

    resp = requests.get(
        'https://app.monetag.com/api/pub/stats/',
        headers={'Authorization': f'Bearer {api_key}'},
        params={
            'date_from': date_str,
            'date_to':   date_str,
            'group_by':  'zone',
        },
        timeout=15,
    )
    resp.raise_for_status()
    rows = resp.json().get('data', resp.json() if isinstance(resp.json(), list) else [])

    result = {}
    for row in rows:
        zone_id = str(row.get('zone_id') or row.get('zoneId', ''))
        revenue = float(row.get('revenue', 0) or 0)
        imps    = int(row.get('impressions', 0) or 0)
        if zone_id and imps > 0:
            result[zone_id] = (revenue / imps) * 1000
    return result
