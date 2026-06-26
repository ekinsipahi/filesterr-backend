"""
Multi-armed bandit for ad network selection.

Three layers:
  1. Segment = {geo}__{device}__{hour_bucket}__{slot}  (contextual key)
  2. Per-segment strategy: Thompson Sampling OR Epsilon-Greedy
  3. MetaBandit: epsilon-greedy at the meta level chooses which
     sub-strategy to use, driven by observed CPM performance.

MetaBandit flow:
  - With probability META_EPSILON → pick sub-strategy randomly (explore)
  - Otherwise → pick sub-strategy with best historical avg CPM (exploit)
  - Sub-strategy stats are kept in Redis (fast, non-critical)
  - Network-level alpha/beta parameters stay in DB (persistent)

Segment:
  geo     = CF-IPCountry code (US, TR, XX …)
  device  = mobile | tablet | desktop
  hour    = night(0-5) | morning(6-11) | afternoon(12-17) | evening(18-23)
  slot    = popunder | inpage_push | banner_728x90 | banner_300x250 | native | …
"""
import json
import logging
import random
from datetime import datetime, timezone

import numpy as np
from django.conf import settings
from django.core.cache import cache
from django.db import transaction

from .models import AdNetwork, AdNetworkStats
from .networks import networks_for_slot

logger = logging.getLogger(__name__)

_CFG    = settings
_PRIORS = _CFG.AD_GEO_PRIORS
_THRESH = _CFG.AD_REWARD_THRESHOLD
_DECAY  = _CFG.AD_DECAY_FACTOR

_PARAM_CACHE_TTL    = 60     # seconds — hot path cache
_STRATEGY_CACHE_TTL = 86400  # 1 day — strategy stats in Redis
_META_EPSILON       = 0.10   # 10 % → random strategy exploration
_EG_EPSILON         = 0.15   # 15 % → random network exploration (epsilon-greedy)

_STRATEGY_THOMPSON  = 'thompson'
_STRATEGY_EPSILON   = 'epsilon_greedy'
_ALL_STRATEGIES     = [_STRATEGY_THOMPSON, _STRATEGY_EPSILON]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hour_bucket(hour: int) -> str:
    if hour < 6:   return 'night'
    if hour < 12:  return 'morning'
    if hour < 18:  return 'afternoon'
    return 'evening'


def _build_segment(context: dict, slot: str = '') -> str:
    geo    = context.get('geo', 'XX').upper()
    device = context.get('device', 'desktop').lower()
    hour   = datetime.now(timezone.utc).hour
    seg    = f'{geo}__{device}__{_hour_bucket(hour)}'
    if slot:
        seg += f'__{slot}'
    return seg


def _active_networks_for_slot(slot: str) -> list[AdNetwork]:
    """Return only networks that are active AND have a zone configured for this slot."""
    names = networks_for_slot(slot)
    if not names:
        return []
    # Only include networks that actually have zone config — prevents fallback mismatch
    from .networks import AD_ZONES
    configured = [n for n in names if AD_ZONES.get(n, {}).get(slot)]
    if not configured:
        return []
    return list(
        AdNetwork.objects.filter(
            name__in=configured,
            status=AdNetwork.Status.ACTIVE,
        ).order_by('priority')
    )


def _geo_prior(geo: str) -> float:
    return _PRIORS.get(geo.upper(), 1.0)


# ── DB param helpers ──────────────────────────────────────────────────────────

def _get_params(network: AdNetwork, segment: str) -> tuple[float, float]:
    cache_key = f'bandit:params:{network.pk}:{segment}'
    cached    = cache.get(cache_key)
    if cached:
        return cached
    stat, _ = AdNetworkStats.objects.get_or_create(
        network=network,
        segment=segment,
        defaults={'alpha': 1.0, 'beta': 1.0},
    )
    params = (stat.alpha, stat.beta)
    cache.set(cache_key, params, timeout=_PARAM_CACHE_TTL)
    return params


def _update_params(network: AdNetwork, segment: str, reward: float, success: bool):
    stat, _ = AdNetworkStats.objects.get_or_create(
        network=network,
        segment=segment,
        defaults={'alpha': 1.0, 'beta': 1.0},
    )
    if success:
        stat.alpha += reward
    else:
        stat.beta += 1.0
    stat.impressions   += 1
    stat.total_revenue += reward * _THRESH
    stat.save(update_fields=['alpha', 'beta', 'impressions', 'total_revenue'])
    cache.delete(f'bandit:params:{network.pk}:{segment}')


# ── Strategy CPM tracking in Redis ────────────────────────────────────────────

def _strategy_key(strategy: str, segment: str) -> str:
    return f'bandit:strategy:{strategy}:{segment}'


def _get_strategy_stats(strategy: str, segment: str) -> dict:
    raw = cache.get(_strategy_key(strategy, segment))
    if raw:
        return json.loads(raw)
    return {'impressions': 0, 'total_cpm': 0.0}


def _record_strategy_reward(strategy: str, segment: str, cpm_usd: float):
    key   = _strategy_key(strategy, segment)
    stats = _get_strategy_stats(strategy, segment)
    stats['impressions'] += 1
    stats['total_cpm']   += (cpm_usd or 0.0)
    cache.set(key, json.dumps(stats), timeout=_STRATEGY_CACHE_TTL)


def _avg_cpm(strategy: str, segment: str) -> float:
    stats = _get_strategy_stats(strategy, segment)
    if stats['impressions'] == 0:
        return 0.0
    return stats['total_cpm'] / stats['impressions']


# ── Thompson Sampling ─────────────────────────────────────────────────────────

class ThompsonSampler:

    def select_network(self, context: dict, slot: str) -> AdNetwork | None:
        networks = _active_networks_for_slot(slot)
        if not networks:
            return None
        segment = _build_segment(context, slot)
        geo     = context.get('geo', '')
        prior   = _geo_prior(geo)
        scores  = {}
        for network in networks:
            alpha, beta = _get_params(network, segment)
            scores[network] = np.random.beta(alpha * prior, beta)
        return max(scores, key=scores.get)

    def record_reward(
        self,
        network: AdNetwork,
        segment: str,
        cpm_usd: float | None,
        filled: bool,
    ):
        if not filled or cpm_usd is None:
            _update_params(network, segment, reward=0.0, success=False)
            return
        success = cpm_usd >= _THRESH
        reward  = cpm_usd / _THRESH if success else 0.0
        _update_params(network, segment, reward=reward, success=success)

    def decay_all(self):
        from django.db.models import F, Value
        from django.db.models.functions import Greatest
        with transaction.atomic():
            AdNetworkStats.objects.update(
                alpha=Greatest(F('alpha') * Value(_DECAY), Value(1.0)),
                beta=Greatest(F('beta')  * Value(_DECAY), Value(1.0)),
            )
        try:
            cache.delete_pattern('bandit:params:*')
        except AttributeError:
            pass


# ── Epsilon-Greedy ────────────────────────────────────────────────────────────

class EpsilonGreedySampler:

    def select_network(self, context: dict, slot: str) -> AdNetwork | None:
        networks = _active_networks_for_slot(slot)
        if not networks:
            return None

        if random.random() < _EG_EPSILON:
            return random.choice(networks)

        segment = _build_segment(context, slot)
        # Single query — fetch all network stats for this segment at once
        stats_map = {
            s['network_id']: s
            for s in AdNetworkStats.objects.filter(
                network__in=networks, segment=segment
            ).values('network_id', 'total_revenue', 'impressions')
        }
        best     = None
        best_cpm = -1.0
        for network in networks:
            s   = stats_map.get(network.pk)
            avg = (s['total_revenue'] / s['impressions']) if s and s['impressions'] > 0 else 0.0
            if avg > best_cpm:
                best_cpm = avg
                best     = network

        return best or networks[0]

    def record_reward(
        self,
        network: AdNetwork,
        segment: str,
        cpm_usd: float | None,
        filled: bool,
    ):
        if not filled or cpm_usd is None:
            _update_params(network, segment, reward=0.0, success=False)
            return
        success = cpm_usd >= _THRESH
        reward  = cpm_usd / _THRESH if success else 0.0
        _update_params(network, segment, reward=reward, success=success)


# ── Meta-Bandit ───────────────────────────────────────────────────────────────

class MetaBandit:
    """
    Two-level bandit.

    Level 1 — strategy selection (meta, epsilon-greedy with CPM feedback).
    Level 2 — network selection per slot (Thompson or Epsilon-Greedy).
    """

    _thompson = ThompsonSampler()
    _eg       = EpsilonGreedySampler()

    def _strategy_map(self) -> dict:
        return {
            _STRATEGY_THOMPSON: self._thompson,
            _STRATEGY_EPSILON:  self._eg,
        }

    def select_network(self, context: dict, slot: str) -> AdNetwork | None:
        strategy_name = self._pick_strategy(context, slot)
        strategy      = self._strategy_map()[strategy_name]
        network       = strategy.select_network(context, slot)
        context['_strategy'] = strategy_name
        return network

    def record_reward(
        self,
        network: AdNetwork,
        segment: str,
        cpm_usd: float | None,
        filled: bool,
        strategy_name: str | None = None,
    ):
        sm     = self._strategy_map()
        chosen = sm.get(strategy_name or _STRATEGY_THOMPSON)
        chosen.record_reward(network, segment, cpm_usd, filled)

        if strategy_name and filled and cpm_usd is not None:
            _record_strategy_reward(strategy_name, segment, cpm_usd)

    def decay_all(self):
        self._thompson.decay_all()

    def _pick_strategy(self, context: dict, slot: str) -> str:
        segment = _build_segment(context, slot)

        if random.random() < _META_EPSILON:
            return random.choice(_ALL_STRATEGIES)

        return max(
            _ALL_STRATEGIES,
            key=lambda s: _avg_cpm(s, segment),
        )


# ── Singleton ─────────────────────────────────────────────────────────────────
sampler = MetaBandit()
