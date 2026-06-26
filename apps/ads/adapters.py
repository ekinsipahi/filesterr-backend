"""
Ad Network Adapters.

Each adapter renders the JavaScript tag for a given (network, slot).
All tags are returned as structured AdTagConfig dicts so the frontend
can inject them safely after hydration — SSR never executes these scripts.
"""
from dataclasses import dataclass, field

from .networks import AD_ZONES, get_zone


@dataclass
class AdTagConfig:
    """Structured tag descriptor sent to the frontend."""
    network:      str
    slot:         str
    tag_type:     str            # see TAG_TYPE_* constants below
    zone_id:      str
    impression_id: str
    # optional fields — populated based on tag_type
    src:          str  = ''
    key:          str  = ''
    width:        int  = 0
    height:       int  = 0
    container_id: str  = ''
    ins_class:    str  = ''
    max_ads:      int  = 1
    extra:        dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {
            'network':       self.network,
            'zone':          self.slot,   # 'zone' avoids Vue's reserved 'slot' prop name
            'tag_type':      self.tag_type,
            'zone_id':       self.zone_id,
            'impression_id': self.impression_id,
        }
        if self.src:          d['src']          = self.src
        if self.key:          d['key']          = self.key
        if self.width:        d['width']        = self.width
        if self.height:       d['height']       = self.height
        if self.container_id: d['container_id'] = self.container_id
        if self.ins_class:    d['ins_class']    = self.ins_class
        if self.max_ads > 1:  d['max_ads']      = self.max_ads
        if self.extra:        d.update(self.extra)
        return d


# ── Adcash needs its lib included once per page ───────────────────────────────
ACLIB_SRC = '//acscdn.com/script/aclib.js'


def build_tag(network: str, slot: str, impression_id: str) -> AdTagConfig | None:
    """
    Returns an AdTagConfig for (network, slot), or None if not configured.
    impression_id is embedded in the config for frontend tracking.
    """
    zone = get_zone(network, slot)
    if zone is None:
        return None

    tag_type = zone['tag_type']
    cfg = AdTagConfig(
        network=network,
        slot=slot,
        tag_type=tag_type,
        zone_id=zone['zone_id'],
        impression_id=impression_id,
    )

    if tag_type == 'script_src':
        cfg.src = zone['src']

    elif tag_type == 'adsterra_native':
        cfg.src          = zone['src']
        cfg.container_id = zone['container_id']

    elif tag_type == 'adsterra_banner':
        cfg.key    = zone['key']
        cfg.width  = zone['width']
        cfg.height = zone['height']
        cfg.src    = zone['src']

    elif tag_type == 'aclib_pop':
        cfg.extra = {'aclib_src': ACLIB_SRC}

    elif tag_type == 'aclib_inpage':
        cfg.max_ads = zone.get('max_ads', 2)
        cfg.extra   = {'aclib_src': ACLIB_SRC}

    elif tag_type == 'aclib_banner':
        cfg.extra = {'aclib_src': ACLIB_SRC}

    elif tag_type == 'monetag_script':
        cfg.src = zone['src']

    elif tag_type == 'hilltop_script':
        cfg.src = zone['src']

    elif tag_type == 'exoclick_ins':
        cfg.ins_class = zone['ins_class']

    elif tag_type == 'exoclick_pop':
        pass  # only zone_id needed; frontend builds the popunder loader

    return cfg
