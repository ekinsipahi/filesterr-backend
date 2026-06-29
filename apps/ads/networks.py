"""
Ad network zone configurations.

SLOT_NETWORKS  — which networks compete per slot (bandit arms)
AD_ZONES       — zone/tag config per (network, slot)

── Adding a new network ────────────────────────────────────────────────────────
1. Add zone configs to AD_ZONES[new_network] = { slot: { zone_id, tag_type, ... } }
2. Add new_network to the relevant SLOT_NETWORKS lists
3. Set AdNetwork.status = 'active' in the DB (migration or admin)

Existing bandit stats for other networks are completely unaffected — each network
has its own AdNetworkStats rows keyed by (network_id, segment). A new network
starts from a fresh alpha=1 / beta=1 prior and competes independently.
────────────────────────────────────────────────────────────────────────────────

Active networks (3):   adsterra, hilltopads, exoclick
Inactive — no API:     monetag
Inactive — pending:    admaven

Adcash notes:
  - Auth: POST /v1/auth username+password → JWT (15 min TTL) — cached in Redis
  - Stats: GET /v1/publishers/{publisher_id}/statistics/publisher-report
  - Zones: aclib_pop (popunder), aclib_inpage (inpage_push), aclib_banner (banners)
  - Zone IDs must be filled in AD_ZONES['adcash'] below — obtain from adcash dashboard
────────────────────────────────────────────────────────────────────────────────
"""

# ── Slot → competing networks ─────────────────────────────────────────────────
# adcash removed — aclib.js fails with URL error until domain is approved in Adcash dashboard
SLOT_NETWORKS: dict[str, list[str]] = {
    'popunder':      ['adsterra', 'hilltopads', 'exoclick'],
    'inpage_push':   ['adsterra', 'hilltopads', 'exoclick'],
    'banner_728x90': ['adsterra', 'exoclick'],
    'banner_300x250':['adsterra', 'hilltopads', 'exoclick'],
    'banner_mobile': ['adsterra', 'exoclick'],
    'native':        ['adsterra', 'exoclick'],
}

# ── Zone configs per (network, slot) ─────────────────────────────────────────
AD_ZONES: dict[str, dict[str, dict]] = {
    # ── Adsterra ──────────────────────────────────────────────────────────────
    'adsterra': {
        'popunder': {
            'zone_id': '29800701',
            'tag_type': 'script_src',
            'src': 'https://pl29901200.effectivecpmnetwork.com/c4/6d/38/c46d38b715b48196d2bdefdc13aa21bf.js',
        },
        'inpage_push': {
            'zone_id': '29800702',
            'tag_type': 'script_src',
            'src': 'https://pl29901201.effectivecpmnetwork.com/e5/59/3b/e5593ba9cb3b909d29975c03256047e6.js',
        },
        'native': {
            'zone_id': '29800704',
            'tag_type': 'adsterra_native',
            'src': 'https://pl29901203.effectivecpmnetwork.com/1a8c3c47762c0334f7b0ba291aac973d/invoke.js',
            'container_id': 'container-1a8c3c47762c0334f7b0ba291aac973d',
        },
        'banner_728x90': {
            'zone_id': '29800705',
            'tag_type': 'adsterra_banner',
            'key': '71b09e989949f2b14b39ea82cc0d3cd6',
            'width': 728,
            'height': 90,
            'src': 'https://www.highperformanceformat.com/71b09e989949f2b14b39ea82cc0d3cd6/invoke.js',
        },
        'banner_mobile': {
            'zone_id': '29800706',
            'tag_type': 'adsterra_banner',
            'key': '0473d126f9ac3ee92bfbe6b4bf419080',
            'width': 320,
            'height': 50,
            'src': 'https://www.highperformanceformat.com/0473d126f9ac3ee92bfbe6b4bf419080/invoke.js',
        },
        'banner_300x250': {
            'zone_id': '29800707',
            'tag_type': 'adsterra_banner',
            'key': 'a8cedb182194db9b87e24c036fcb2ad7',
            'width': 300,
            'height': 250,
            'src': 'https://www.highperformanceformat.com/a8cedb182194db9b87e24c036fcb2ad7/invoke.js',
        },
    },

    # ── Adcash ────────────────────────────────────────────────────────────────
    # Zone IDs come from the Adcash publisher dashboard → Zones → Zone ID column.
    # Tag type: aclib_pop (popunder), aclib_inpage (in-page push), aclib_banner (banners).
    # Until zone IDs are filled in, adcash is silently excluded by _active_networks_for_slot.
    'adcash': {
        'popunder': {
            'zone_id': '11515242',
            'tag_type': 'aclib_pop',
        },
        'inpage_push': {
            'zone_id': '11515254',
            'tag_type': 'aclib_inpage',
            'max_ads': 2,
        },
        'banner_728x90': {
            'zone_id': '11515206',
            'tag_type': 'aclib_banner',
        },
        'banner_300x250': {
            'zone_id': '11515214',
            'tag_type': 'aclib_banner',
        },
        'banner_mobile': {
            'zone_id': '11515222',
            'tag_type': 'aclib_banner',
        },
    },

    # ── Monetag ───────────────────────────────────────────────────────────────
    'monetag': {
        'popunder': {
            'zone_id': '11201032',
            'tag_type': 'monetag_script',
            'src': 'https://al5sm.com/tag.min.js',
        },
        'inpage_push': {
            'zone_id': '11201033',
            'tag_type': 'monetag_script',
            'src': 'https://nap5k.com/tag.min.js',
        },
        'native': {
            'zone_id': '11201034',
            'tag_type': 'monetag_script',
            'src': 'https://n6wxm.com/vignette.min.js',
        },
    },

    # ── ExoClick ──────────────────────────────────────────────────────────────
    # exoclick_ins: loads a.magsrv.com/ad-provider.js + <ins data-zoneid="...">
    # exoclick_pop: loads pemsrv.com/popunder1000.js via data-exo-* attributes
    'exoclick': {
        'popunder': {
            'zone_id':  '5959396',
            'tag_type': 'exoclick_pop',
        },
        'inpage_push': {
            'zone_id':   '5959398',
            'tag_type':  'exoclick_ins',
            'ins_class': 'eas6a97888e42',
        },
        'banner_728x90': {
            'zone_id':   '5959394',
            'tag_type':  'exoclick_ins',
            'ins_class': 'eas6a97888e2',
        },
        'banner_300x250': {
            'zone_id':   '5959400',
            'tag_type':  'exoclick_ins',
            'ins_class': 'eas6a97888e2',
        },
        'banner_mobile': {
            'zone_id':   '5959402',
            'tag_type':  'exoclick_ins',
            'ins_class': 'eas6a97888e10',
        },
        'native': {
            'zone_id':   '5959406',
            'tag_type':  'exoclick_ins',
            'ins_class': 'eas6a97888e20',
        },
    },

    # ── HillTopAds ────────────────────────────────────────────────────────────
    'hilltopads': {
        'popunder': {
            'zone_id': '7171565',
            'tag_type': 'hilltop_script',
            'src': '//funny-tooth.com/c.Dz9q6Dbg2J5NlBSVW/Qy9oNKzQEC3OMUTbUp2_NuS/0A3HMmTBcNxjN/T/Ys5H',
        },
        'banner_300x250': {
            'zone_id': '7171573',
            'tag_type': 'hilltop_script',
            'src': '//prizefamily.com/b.XHVSsXdrG/ln0-YOW/co/Oegmb9Tu/ZgUWlqkjPtTrc/xbN/zCEd1/NQz/MVttNgzwE/3zMzTeUh3NNYwr',
        },
        'inpage_push': {
            'zone_id': '7171589',
            'tag_type': 'hilltop_script',
            'src': '//prizefamily.com/bJXKVPsCd.Gel/0/YaWlco/-e/ma9FuQZJUZlAkVPSTZcTx/NqzIE/1FOHDOk/tANIzcEC3CMJTlUK5PM/we',
        },
    },

    # ── AdMaven (populate after verification) ─────────────────────────────────
    'admaven': {},
}


def get_zone(network: str, slot: str) -> dict | None:
    """Returns zone config or None if not configured."""
    return AD_ZONES.get(network, {}).get(slot)


def networks_for_slot(slot: str) -> list[str]:
    """Returns network names that compete for this slot."""
    return SLOT_NETWORKS.get(slot, [])
