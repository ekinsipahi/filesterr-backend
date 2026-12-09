"""
apps/promoted/audience.py — who the visitor is, for choosing which campaign to offer first.
Same rules as Linksterr gateway/audience.py (update both together).

Owner 2026-12-09: the IP country alone is not enough. Instagram is blocked in Russia, so Russian speakers arrive
through a VPN with a foreign IP, and TikTok is blocked in some countries. The gate request (frontend gateApi.js)
sends three browser signals next to `lang`:

  pl = navigator.language (the device's PREFERRED language; Accept-Language's first entry is the fallback)
  kb = 8 characters from navigator.keyboard.getLayoutMap() (desktop Chromium), keys in this order:
       KeyQ, KeyA, KeyS, KeyY, Semicolon, Quote, BracketLeft, BracketRight
  tz = Intl time zone (a VPN does not change it)

Each campaign ranks the visitor (PromotedCampaign.priority_rank): keyboard in its priority_languages 3 > preferred
language 2 > English-if-listed or a priority country 1 — owner: "klavye rusça → yapıştır, yoksa geoya bakarız".

Only the ORDER of the offer changes. Which impressions count (clean IP only) is untouched; nothing here is trusted
for pay, so a spoofed value can at most change which campaign this one visitor is offered.
"""
import re
import time
from dataclasses import dataclass
from functools import lru_cache

# Where a platform does not open without a VPN: only applies to a clean IP from these countries. Linksterr sends its
# current lists with the campaigns (mirror_campaigns → save_blocked); these are the defaults until it has.
BLOCKED_DEFAULT = {
    "instagram": "RU,IR,CN,KP,TM",
    "tiktok": "IN,AF,IR,CN,KP,KG,JO",
}
BLOCKED_KEY = "blocked:"            # PromotedSyncState key prefix (+ platform)
_BLOCKED_TTL = 300                  # seconds the lists are kept in this process
_blocked_cache = {"at": 0.0, "lists": None}

_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8}){0,3}$")
_CODE_RE = re.compile(r"^[a-z]{2,3}$")
_ISO2_RE = re.compile(r"^[A-Z]{2}$")
_CYR = re.compile(r"[Ѐ-ӿ]")


@dataclass
class Audience:
    cc: str = ""                 # IP country (ISO2, upper)
    tunnel: bool = False         # VPN / proxy / hosting IP — the IP country is not where they are
    lang: str = ""               # preferred language, primary subtag (ru, it, es …)
    kb: str = ""                 # keyboard layout language (ru, uk, it …) or ""
    tz: str = ""                 # IANA time zone
    tzc: str = ""                # time zone's country (ISO2)

    @property
    def countries(self) -> list:
        """Where the visitor probably is: the IP (unless it is a tunnel and the time zone says more) + time zone."""
        out = []
        if self.cc and not (self.tunnel and self.tzc):
            out.append(self.cc)
        if self.tzc and self.tzc not in out:
            out.append(self.tzc)
        return out

    def in_geo(self, spec: str) -> bool:
        from .regions import matches_country
        if not (spec or "").strip():
            return False
        return any(matches_country(spec, c) for c in self.countries)

    @property
    def blocked(self) -> set:
        """Platforms this visitor cannot open (clean IP in a country that blocks them)."""
        if self.tunnel or not self.cc:
            return set()
        return {p for p, codes in blocked_lists().items() if self.cc in codes}

    def record(self) -> dict:
        """What is stored on the exposure (PromotedExposure.audience)."""
        d = {"lang": self.lang, "kb": self.kb, "tz": self.tz, "tzc": self.tzc}
        return {k: v for k, v in d.items() if v}


def parse_languages(spec: str) -> set:
    return {t.strip().lower() for t in (spec or "").replace(";", ",").split(",") if _CODE_RE.match(t.strip().lower())}


def clean_languages(spec) -> str:
    """priority_languages as stored: valid codes only, sorted, at most 120 chars."""
    out = ""
    for code in sorted(parse_languages(str(spec or ""))):
        if len(out) + len(code) + 1 > 120:
            break
        out = f"{out},{code}" if out else code
    return out


# ── blocked platforms (Linksterr's lists, kept in PromotedSyncState) ─────────
def _codes(raw) -> set:
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple, set)):
        return set()
    return {str(c).strip().upper() for c in raw if _ISO2_RE.match(str(c).strip().upper())}


def blocked_lists() -> dict:
    now = time.monotonic()
    if _blocked_cache["lists"] is not None and now - _blocked_cache["at"] < _BLOCKED_TTL:
        return _blocked_cache["lists"]
    out = {p: _codes(d) for p, d in BLOCKED_DEFAULT.items()}
    try:
        from .models import PromotedSyncState
        for row in PromotedSyncState.objects.filter(key__in=[BLOCKED_KEY + p for p in BLOCKED_DEFAULT]):
            out[row.key[len(BLOCKED_KEY):]] = _codes(row.value)
    except Exception:                                    # noqa: BLE001 — no table yet: the defaults
        pass
    _blocked_cache.update(at=now, lists=out)
    return out


def save_blocked(remote) -> dict:
    """Store Linksterr's `blocked_platforms` ({"instagram": ["RU", …], …}). Unknown platforms and malformed codes are
    dropped; a list that does not fit (more than 21 countries) is ignored and the previous one stays."""
    from .models import PromotedSyncState
    saved = {}
    if not isinstance(remote, dict):
        return saved
    for platform in BLOCKED_DEFAULT:
        if platform not in remote:
            continue
        value = ",".join(sorted(_codes(remote[platform])))
        if len(value) > 64:
            continue
        if PromotedSyncState.get(BLOCKED_KEY + platform, None) != value:
            PromotedSyncState.put(BLOCKED_KEY + platform, value)
            saved[platform] = value
    _blocked_cache.update(at=0.0, lists=None)
    return saved


# ── signals ──────────────────────────────────────────────────────────────────
def primary(tag: str) -> str:
    tag = (tag or "").strip()
    if not _LANG_RE.match(tag):
        return ""
    return tag.split("-")[0].lower()


def preferred_from_header(header: str) -> str:
    """Accept-Language's first entry ("ru-RU,ru;q=0.9,en;q=0.8" → "ru")."""
    first = (header or "").split(",")[0].split(";")[0].strip()
    return primary(first)


def _zone_tab() -> str:
    try:
        from importlib.resources import files
        return files("tzdata").joinpath("zoneinfo", "zone.tab").read_text(encoding="utf-8")
    except Exception:                                    # noqa: BLE001
        pass
    try:
        with open("/usr/share/zoneinfo/zone.tab", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


@lru_cache(maxsize=1)
def _tz_country() -> dict:
    try:
        import pytz
        return {tz: cc.upper() for cc, zones in pytz.country_timezones.items() for tz in zones}
    except Exception:                                    # noqa: BLE001 — fall back to zone.tab
        pass
    out = {}
    for line in _zone_tab().splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and not line.startswith("#") and _ISO2_RE.match(parts[0]):
            out[parts[2].strip()] = parts[0]
    return out


def tz_country(tz: str) -> str:
    return _tz_country().get(tz or "", "")


def keyboard_language(chars: str) -> str:
    """The layout's language from the characters on 8 keys, in this order:
    KeyQ, KeyA, KeyS, KeyY, Semicolon, Quote, BracketLeft, BracketRight (what gateApi.js sends)."""
    s = (chars or "")[:8].lower()
    if len(s) < 8:
        return ""
    q, a, _s, y, semi, quote, bl, _br = s
    if _CYR.search(s):
        if set(s) & set("іїєґ"):
            return "uk"
        if "ў" in s:
            return "be"
        return "ru"
    if re.search(r"[؀-ۿ]", s):
        return "ar"
    if re.search(r"[Ͱ-Ͽ]", s):
        return "el"
    if re.search(r"[֐-׿]", s):
        return "he"
    if semi == "ò" or quote == "à" or bl == "è":
        return "it"
    if semi == "ñ":
        return "es"
    if semi == "ş" or bl == "ğ":
        return "tr"
    if semi == "ç":
        return "pt"
    if semi == "ö" or quote == "ä" or bl == "ü" or y == "z":
        return "de"
    if q == "a" and a == "q":
        return "fr"
    return ""


def clean_client(params) -> dict:
    """The browser signals from the gate request (query params pl / kb / tz), validated; anything malformed is
    dropped."""
    out = {}
    try:
        pl = str(params.get("pl") or "").strip()[:35]
        kb = str(params.get("kb") or "")
        tz = str(params.get("tz") or "").strip()
    except Exception:                                    # noqa: BLE001
        return out
    if pl and _LANG_RE.match(pl):
        out["l"] = pl
    if len(kb) == 8:
        out["k"] = kb
    if tz and len(tz) <= 40 and tz_country(tz):
        out["z"] = tz
    return out


def build(cc="", tunnel=False, header="", client=None) -> Audience:
    client = client or {}
    tz = client.get("z", "")
    return Audience(cc=(cc or "").strip().upper()[:2], tunnel=bool(tunnel),
                    lang=primary(client.get("l", "")) or preferred_from_header(header),
                    kb=keyboard_language(client.get("k", "")), tz=tz, tzc=tz_country(tz))


def from_request(request, geo: dict) -> Audience:
    """At the gate: services.visitor_geo + Accept-Language + the browser signals."""
    params = getattr(request, "query_params", None) or getattr(request, "GET", {})
    return build(cc=geo.get("country", ""),
                 tunnel=bool(geo.get("is_proxy") or geo.get("is_vpn") or geo.get("is_hosting")),
                 header=request.META.get("HTTP_ACCEPT_LANGUAGE", ""), client=clean_client(params))


def from_record(rec, cc="", tunnel=False) -> Audience:
    """The audience again from a stored record (the signed choice token)."""
    rec = rec if isinstance(rec, dict) else {}
    tz = rec.get("tz") if isinstance(rec.get("tz"), str) else ""
    return Audience(cc=(cc or "").strip().upper()[:2], tunnel=bool(tunnel),
                    lang=rec.get("lang") if isinstance(rec.get("lang"), str) else "",
                    kb=rec.get("kb") if isinstance(rec.get("kb"), str) else "", tz=tz, tzc=tz_country(tz))


def as_audience(who) -> Audience:
    """Old callers pass the IP country string; new ones an Audience."""
    if isinstance(who, Audience):
        return who
    return Audience(cc=(who or "").strip().upper()[:2] if isinstance(who, str) else "")
