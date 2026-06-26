"""
AdService — single entry point for ad zone selection.

Views call select_zone(slot, context) and get back a structured
AdTagConfig dict that the frontend renders client-side.
"""
from dataclasses import dataclass

from .adapters import AdTagConfig, build_tag
from .bandit import sampler, _build_segment
from .models import AdNetwork, AdImpression
from .networks import networks_for_slot


class AdService:

    def select_zone(self, slot: str, context: dict) -> AdTagConfig | None:
        """
        slot    : 'popunder' | 'inpage_push' | 'banner_728x90' | 'banner_300x250' |
                  'banner_mobile' | 'native'
        context : {'geo', 'device', 'is_bot', …}

        Returns AdTagConfig for the winning network, or None if no network
        is active for this slot / bot detected.
        """
        if context.get('is_bot'):
            return None

        network = sampler.select_network(context, slot)
        if network is None:
            return None

        import uuid
        impression_id = str(uuid.uuid4())

        tag = build_tag(network.name, slot, impression_id)
        if tag is None:
            # Network has no zone for this slot; try others in priority order
            tag = self._fallback(exclude=network, slot=slot, impression_id=impression_id)

        if tag is None:
            return None

        # Record impression — cpm filled later by stats puller
        AdImpression.objects.create(
            id=impression_id,
            network=network,
            segment=_build_segment(context, slot),
            slot=slot,
            strategy=context.get('_strategy', 'thompson'),
            cpm=None,
            filled=False,
        )

        return tag

    def record_reward(
        self,
        impression_id: str,
        cpm_usd: float | None,
        filled: bool,
    ):
        """Called by stats puller tasks when CPM data arrives."""
        try:
            impression = AdImpression.objects.select_related('network').get(
                id=impression_id
            )
        except AdImpression.DoesNotExist:
            return

        if impression.cpm is not None:  # already updated
            return

        impression.cpm    = cpm_usd
        impression.filled = filled
        impression.save(update_fields=['cpm', 'filled'])

        sampler.record_reward(
            network=impression.network,
            segment=impression.segment,
            cpm_usd=cpm_usd,
            filled=filled,
            strategy_name=impression.strategy,
        )

    # ── internal ──────────────────────────────────────────────────────────────

    @staticmethod
    def _fallback(exclude: AdNetwork, slot: str, impression_id: str) -> AdTagConfig | None:
        others = (
            AdNetwork.objects
            .filter(status=AdNetwork.Status.ACTIVE)
            .exclude(pk=exclude.pk)
            .order_by('priority')
        )
        for network in others:
            tag = build_tag(network.name, slot, impression_id)
            if tag:
                return tag
        return None


ad_service = AdService()
