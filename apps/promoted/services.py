"""
apps/promoted/services.py — who gets a gate, which campaign, and the counters.

Selection follows Linksterr (gateway/promoted.py): campaigns targeting the visitor's
country (or listing it as a priority country) come first, then global ones; inside a
pool only the top `priority` tier competes (tier_first), weighted by priority × heat.

One deliberate difference (owner 2026-12-09: "takip etmeden devam edemeyecek"):
Linksterr moves on to another campaign once a device has *seen* one. Here a campaign
that was shown but not confirmed comes back on reload, so reloading never skips the
gate — but its impression is counted only once (the PromotedExposure row).
A device that has confirmed every live campaign gets no gate.

Platform choice (Linksterr promoted_platform_options / render_platform_choice): when both
Instagram and TikTok have a campaign for this visitor, the visitor first picks a platform;
only the picked campaign gets an exposure row and an impression.

Language before geo (owner 2026-12-09, same as Linksterr): the gate request carries the browser's
preferred language, keyboard layout and time zone (audience.py). Campaigns rank the visitor —
keyboard 3 > preferred language 2 > English-if-listed or priority country 1 — and only the highest
rank goes first. A clean IP never gets a platform its country blocks (Instagram in Russia …).
"""
import logging
import random
import re
import uuid

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from .audience import as_audience, from_record, from_request
from .models import PromotedCampaign, PromotedDailyStat, PromotedExposure

logger = logging.getLogger(__name__)

PAID_PLANS = ("premium", "pro", "promax")
PLACEMENTS = ("download", "upload")

DEVICE_COOKIE = "fstr_did"
DEVICE_COOKIE_MAX_AGE = 365 * 86400
DONE_COOKIE = "fstr_promo_done"          # campaigns this browser confirmed (exclusion only)
DONE_COOKIE_MAX_AGE = 180 * 86400
_DEVICE_RE = re.compile(r"^[0-9a-f]{32}$")

TOKEN_SALT = "filesterr.promoted.gate.v1"
TOKEN_MAX_AGE = 12 * 3600
CHOICE_SALT = "filesterr.promoted.choice.v1"
CHOICE_PLATFORMS = ("instagram", "tiktok")

BACK_BOUNCE_SEC = 3       # came back faster than this → did not follow
BACK_LIKELY_SEC = 8       # stayed away at least this long → probably followed
BACK_CAP_SEC = 120        # longer = got distracted; clipped


def enabled() -> bool:
    return bool(getattr(settings, "PROMOTED_GATE_ENABLED", True))


# ── who is exempt ─────────────────────────────────────────────────────────────
def visitor_is_premium(request) -> bool:
    user = getattr(request, "user", None)
    return bool(user and user.is_authenticated and getattr(user, "plan", "") in PAID_PLANS)


def owner_switched_off(file_obj) -> bool:
    """A paid-plan owner turned the sponsor step off for this file (File.gate_off); it then earns nothing."""
    from apps.files.api.serializers import file_has_ads
    return file_obj is not None and not file_has_ads(file_obj)


def is_bot(request) -> bool:
    ua = getattr(request, "user_agent", None)
    return bool(ua and ua.is_bot)


# ── device + cookies ─────────────────────────────────────────────────────────
def device_from_request(request) -> tuple:
    """(device id, is_new). The id lives in an HttpOnly cookie; a malformed value is replaced."""
    raw = (request.COOKIES.get(DEVICE_COOKIE) or "").strip().lower()
    if _DEVICE_RE.match(raw):
        return raw, False
    return uuid.uuid4().hex, True


def set_device_cookie(response, device: str) -> None:
    response.set_cookie(DEVICE_COOKIE, device, max_age=DEVICE_COOKIE_MAX_AGE, httponly=True,
                        samesite="Lax", secure=not settings.DEBUG)


def done_ids(request) -> set:
    out = set()
    for part in (request.COOKIES.get(DONE_COOKIE) or "").split(",")[:50]:
        part = part.strip()
        if part.isdigit() and len(part) <= 9:
            out.add(int(part))
    return out


def add_done_cookie(request, response, campaign_id: int) -> None:
    ids = done_ids(request)
    ids.add(int(campaign_id))
    response.set_cookie(DONE_COOKIE, ",".join(str(i) for i in sorted(ids)[-50:]), max_age=DONE_COOKIE_MAX_AGE,
                        httponly=True, samesite="Lax", secure=not settings.DEBUG)


# ── geo ──────────────────────────────────────────────────────────────────────
def visitor_geo(request) -> dict:
    """{'country', 'ip', 'is_proxy', 'is_vpn', 'is_hosting'} — never raises."""
    ip = getattr(request, "client_ip", None) or ""
    try:
        from apps.core.services.geoip import classify, lookup
        geo = getattr(request, "geo", None) or lookup(ip)
        cls = classify(geo)
        return {"country": (geo.get("country_code") or "")[:2].upper(), "ip": ip or None,
                "is_proxy": bool(geo.get("proxy")), "is_vpn": bool(cls.get("is_vpn")),
                "is_hosting": bool(geo.get("hosting"))}
    except Exception as e:  # noqa: BLE001 — geo is best-effort
        logger.warning("promoted geo lookup failed: %s", e)
        return {"country": "", "ip": ip or None, "is_proxy": False, "is_vpn": False, "is_hosting": False}


def is_clean(geo: dict) -> bool:
    return not (geo["is_proxy"] or geo["is_vpn"] or geo["is_hosting"])


# ── selection (Linksterr gateway/promoted.py) ────────────────────────────────
def live_campaigns(placement: str) -> list:
    return [c for c in PromotedCampaign.objects.filter(status="active", enabled_here=True)
            if c.serves(placement) and c.is_live()]


def best_priority(campaigns: list, aud) -> list:
    """The campaigns that want this visitor most (highest PromotedCampaign.priority_rank > 0), or []."""
    ranked = [(c.priority_rank(aud), c) for c in campaigns]
    top = max((r for r, _ in ranked), default=0)
    return [c for r, c in ranked if r == top] if top > 0 else []


def reachable(campaigns: list, aud) -> list:
    """Campaigns of platforms the visitor can open (no Instagram for a clean Russian IP …)."""
    blocked = as_audience(aud).blocked
    return [c for c in campaigns if c.platform not in blocked] if blocked else list(campaigns)


def tier_first(pool: list, country) -> list:
    """Campaigns that want this visitor (language or country) always stay; of the rest only the top
    `priority` tier competes (lower tiers come once the device has seen the top ones).
    country = the IP country string or an audience.Audience."""
    if not pool:
        return pool
    cc = as_audience(country)
    mine = [c for c in pool if c.is_priority_for(cc) or (c.has_country_targeting and c.matches_country(cc))]
    rest = [c for c in pool if c not in mine]
    if not rest:
        return mine
    top = max(int(c.priority or 1) for c in rest)
    return mine + [c for c in rest if int(c.priority or 1) == top]


def eligible(country, placement: str, exclude=frozenset(), live=None) -> list:
    cc = as_audience(country)
    live = reachable([c for c in (live if live is not None else live_campaigns(placement))
                      if c.pk not in exclude], cc)
    specific = [c for c in live if c.has_country_targeting and c.matches_country(cc)]
    global_pool = [c for c in live if not c.has_country_targeting]
    first = best_priority(specific + global_pool, cc)
    if first:
        return first
    return tier_first(specific or global_pool, cc)


def pick(pool: list):
    if not pool:
        return None
    return random.choices(pool, weights=[c.weight() for c in pool], k=1)[0]


def _targets(campaign, country) -> bool:
    """Runs for this visitor: its countries match and the visitor can open its platform."""
    aud = as_audience(country)
    return ((not campaign.has_country_targeting or campaign.matches_country(aud))
            and campaign.platform not in aud.blocked)


# ── counters ─────────────────────────────────────────────────────────────────
def _bump(exposure, field: str, extra=None) -> None:
    """Campaign total + (UTC day, country, placement) row, atomically."""
    if field:
        PromotedCampaign.objects.filter(pk=exposure.campaign_id).update(**{field: F(field) + 1})
    day = timezone.now().date()
    row, _ = PromotedDailyStat.objects.get_or_create(
        campaign_id=exposure.campaign_id, date=day, country=exposure.country or "", placement=exposure.placement)
    upd = dict(extra or {})
    if field:
        upd[field] = F(field) + 1
    PromotedDailyStat.objects.filter(pk=row.pk).update(**upd)


# ── the gate ─────────────────────────────────────────────────────────────────
def _excluded(request, device: str) -> set:
    """Campaigns this visitor already followed: this device, this account, this browser's cookie."""
    confirmed = set(PromotedExposure.objects.filter(device=device, confirmed_at__isnull=False)
                    .values_list("campaign_id", flat=True))
    user = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
    if user is not None:   # followed on another device → never ask this account again
        confirmed |= set(PromotedExposure.objects.filter(user=user, confirmed_at__isnull=False)
                         .values_list("campaign_id", flat=True))
    return confirmed | done_ids(request)


def _reserve(request, campaign, device: str, placement: str, file_obj, geo: dict, audience=None):
    """Create the (campaign, device) exposure and count its impression; None if it already exists."""
    now = timezone.now()
    user = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
    try:
        with transaction.atomic():
            exp = PromotedExposure.objects.create(
                campaign=campaign, device=device, placement=placement, file=file_obj, user=user,
                country=geo["country"], ip_address=geo["ip"], is_proxy=geo["is_proxy"], is_vpn=geo["is_vpn"],
                is_hosting=geo["is_hosting"], counted=is_clean(geo), first_shown_at=now, last_shown_at=now,
                updated_at=now, audience=audience or None)
    except IntegrityError:
        return None
    if exp.counted:
        _bump(exp, "impressions")
    exp.campaign = campaign
    return exp


def platform_options(candidates: list, country, preferred: dict = None) -> dict:
    """{"instagram": c, "tiktok": c} when both platforms have a campaign for this visitor, else {}.
    Per platform: the campaign this visitor already picked but hasn't followed yet (preferred), else
    the campaigns that rank the visitor highest (language, then country), then country-targeted ones,
    then the rest (top tier), weighted — same order as Linksterr. A platform the visitor's clean IP
    cannot open is never offered (so there is no choice)."""
    if not getattr(settings, "PROMOTED_PLATFORM_CHOICE", True):
        return {}
    cc = as_audience(country)
    out = {}
    for platform in CHOICE_PLATFORMS:
        if platform in cc.blocked:
            continue
        if (preferred or {}).get(platform) is not None:
            out[platform] = preferred[platform]
            continue
        same = [c for c in candidates if c.platform == platform]
        same = (best_priority(same, cc)
                or [c for c in same if c.has_country_targeting and c.matches_country(cc)]
                or tier_first(same, cc))
        chosen = pick(same)
        if chosen is not None:
            out[platform] = chosen
    return out if len(out) == len(CHOICE_PLATFORMS) else {}


def gate_for(request, placement: str, device: str, file_obj=None, allow_choice: bool = False) -> tuple:
    """(PromotedExposure | {"choices": {platform: campaign}} | None, reason).
    Creates/refreshes the device's exposure row; with allow_choice and two platforms available
    it returns the choice instead and creates nothing (reason "choice")."""
    if not enabled():
        return None, "disabled"
    if placement not in PLACEMENTS:
        return None, "bad_placement"
    if is_bot(request):
        return None, "bot"
    if visitor_is_premium(request):
        return None, "visitor_premium"
    if placement == "download" and owner_switched_off(file_obj):
        return None, "owner_off"

    live = {c.pk: c for c in live_campaigns(placement)}
    if not live:
        return None, "no_campaigns"
    geo = visitor_geo(request)
    cc = from_request(request, geo)          # IP + preferred language + keyboard + time zone
    now = timezone.now()
    mine = PromotedExposure.objects.filter(device=device)
    exclude = _excluded(request, device)
    seen = set(mine.values_list("campaign_id", flat=True))
    pending = [exp for exp in mine.filter(confirmed_at__isnull=True, campaign_id__in=list(live))
               .order_by("-last_shown_at")
               if exp.campaign_id not in exclude and _targets(live[exp.campaign_id], cc)]

    # 0) Instagram or TikTok? — the visitor picks (also on a return visit: a campaign they picked
    #    but didn't follow stays the option for its platform, so they can still switch platforms)
    if allow_choice:
        preferred = {}
        for exp in pending:
            preferred.setdefault(live[exp.campaign_id].platform, live[exp.campaign_id])
        candidates = [c for c in live.values() if c.pk not in exclude and c.pk not in seen and _targets(c, cc)]
        options = platform_options(candidates, cc, preferred=preferred)
        if options:
            return {"choices": options, "audience": cc.record()}, "choice"

    # 1) shown before, not confirmed, still running for this visitor → show it again
    for exp in pending:
        PromotedExposure.objects.filter(pk=exp.pk).update(shows=F("shows") + 1, last_shown_at=now, updated_at=now)
        exp.campaign = live[exp.campaign_id]
        return exp, "pending"

    # 2) a campaign this device has never seen
    pool = eligible(cc, placement, exclude=exclude | seen, live=list(live.values()))
    while pool:
        campaign = pick(pool)
        exp = _reserve(request, campaign, device, placement, file_obj, geo, cc.record())
        if exp is None:                        # a parallel request reserved it — choose another
            pool = [c for c in pool if c.pk != campaign.pk]
            continue
        return exp, "new"
    # nothing left to ask: "all_done" when they already followed something, else nothing fits them
    return None, ("all_done" if exclude else "none_left")


# ── platform choice: signed offer → the visitor's pick becomes the exposure ──
def make_choice_token(device: str, placement: str, file_obj, options: dict, audience=None) -> str:
    data = {"d": device, "p": placement, "f": str(file_obj.pk) if file_obj is not None else None,
            "c": {platform: c.pk for platform, c in options.items()}}
    if audience:
        data["a"] = audience                   # the signals the offer used, stored on the exposure
    return signing.dumps(data, salt=CHOICE_SALT, compress=True)


def choose(request, token: str, platform: str) -> tuple:
    """(PromotedExposure | None, reason) for the platform picked from a choice offer.
    reasons: invalid_token, bad_platform, gone (campaign ended/followed meanwhile), pending, new."""
    try:
        data = signing.loads(str(token or ""), salt=CHOICE_SALT, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature:
        return None, "invalid_token"
    device, _ = device_from_request(request)
    if not isinstance(data, dict) or data.get("d") != device:
        return None, "invalid_token"
    pk = (data.get("c") or {}).get(str(platform or ""))
    placement = data.get("p")
    if not pk or placement not in PLACEMENTS:
        return None, "bad_platform"
    campaign = next((c for c in live_campaigns(placement) if c.pk == pk), None)
    if campaign is None or campaign.pk in _excluded(request, device):
        return None, "gone"
    existing = PromotedExposure.objects.filter(campaign=campaign, device=device).first()
    if existing is not None:                   # picked again / double tap: same row, no new impression
        now = timezone.now()
        PromotedExposure.objects.filter(pk=existing.pk).update(shows=F("shows") + 1, last_shown_at=now,
                                                               updated_at=now)
        existing.campaign = campaign
        return existing, "pending"
    file_obj = None
    if data.get("f"):
        from apps.files.models import File
        file_obj = File.objects.filter(pk=data["f"]).first()
    geo = visitor_geo(request)
    exp = _reserve(request, campaign, device, placement, file_obj, geo,
                   from_record(data.get("a"), geo["country"]).record())
    if exp is None:
        exp = PromotedExposure.objects.get(campaign=campaign, device=device)
        exp.campaign = campaign
        return exp, "pending"
    return exp, "new"


# ── signed token tying click/confirm/back to one exposure on one device ─────
def make_token(exposure) -> str:
    return signing.dumps({"x": exposure.pk, "d": exposure.device}, salt=TOKEN_SALT, compress=True)


def exposure_from_token(request, token: str):
    """The exposure, or None if the token is bad/expired or belongs to another device."""
    try:
        data = signing.loads(token or "", salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
        return None
    cookie = (request.COOKIES.get(DEVICE_COOKIE) or "").strip().lower()
    if cookie and cookie != data.get("d"):
        return None
    return PromotedExposure.objects.select_related("campaign").filter(pk=data.get("x"), device=data.get("d")).first()


# ── visitor actions ──────────────────────────────────────────────────────────
def record_click(exposure) -> None:
    now = timezone.now()
    first = PromotedExposure.objects.filter(pk=exposure.pk, clicked_at__isnull=True).update(
        clicked_at=now, clicks=F("clicks") + 1, updated_at=now)
    if not first:
        PromotedExposure.objects.filter(pk=exposure.pk).update(clicks=F("clicks") + 1)
    elif exposure.counted:
        _bump(exposure, "clicks")


def record_confirm(exposure, username: str = "", typing: str = "", turnstile: str = "") -> str:
    """'ok' | 'already' | 'not_clicked'. Counted only for clean traffic whose Turnstile did not fail/skip."""
    if exposure.clicked_at is None and not PromotedExposure.objects.filter(
            pk=exposure.pk, clicked_at__isnull=False).exists():
        return "not_clicked"
    counted = exposure.counted and turnstile in ("ok", "")
    now = timezone.now()
    won = PromotedExposure.objects.filter(pk=exposure.pk, confirmed_at__isnull=True).update(
        confirmed_at=now, updated_at=now, username=(username or "")[:40], typing=(typing or "")[:40],
        turnstile=(turnstile or "")[:8], confirm_counted=counted)
    if not won:
        return "already"
    if counted:
        _bump(exposure, "confirms")
    return "ok"


def record_back(exposure, seconds) -> None:
    try:
        sec = max(0, min(BACK_CAP_SEC, int(float(seconds))))
    except (TypeError, ValueError):
        return
    if not PromotedExposure.objects.filter(pk=exposure.pk, back_sec__isnull=True).update(
            back_sec=sec, updated_at=timezone.now()):
        return                                     # only the first return counts
    if not exposure.counted:
        return
    extra = {"returns": F("returns") + 1, "away_sec_sum": F("away_sec_sum") + sec}
    if sec < BACK_BOUNCE_SEC:
        extra["back_bounce"] = F("back_bounce") + 1
    elif sec >= BACK_LIKELY_SEC:
        extra["back_likely"] = F("back_likely") + 1
    _bump(exposure, "", extra)


DWELL_CAP_SEC = 3600


def record_dwell(exposure, seconds) -> None:
    """Visible seconds on the download page (FollowGate beacon). One value per UTC day: the first beacon of a
    day starts it, later ones only raise it. Linksterr counts the uploader's visitor at >= 5 s."""
    try:
        sec = max(0, min(DWELL_CAP_SEC, int(float(seconds))))
    except (TypeError, ValueError):
        return
    now = timezone.now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)        # USE_TZ → UTC
    qs = PromotedExposure.objects.filter(pk=exposure.pk)
    if qs.filter(Q(dwell_at__isnull=True) | Q(dwell_at__lt=day_start)).update(
            dwell_sec=sec, dwell_at=now, updated_at=now):
        return
    qs.filter(dwell_at__gte=day_start, dwell_sec__lt=sec).update(dwell_sec=sec, updated_at=now)


def record_premium_click(exposure) -> None:
    now = timezone.now()
    won = PromotedExposure.objects.filter(pk=exposure.pk, premium_clicked_at__isnull=True).update(
        premium_clicked_at=now, updated_at=now)
    if won and exposure.counted:
        _bump(exposure, "premium_clicks")


# ── texts in the visitor's language ─────────────────────────────────────────
_FALLBACK = {
    "instagram": {"done": "I followed — Continue →", "wait": "Tap the button above first to continue.",
                  "ok": "Followed? Tap I followed to continue ↓"},
    "youtube": {"done": "I subscribed — Continue →", "wait": "Tap Subscribe above first to continue.",
                "ok": "Subscribed? Tap I subscribed to continue ↓"},
}
_PLATFORM_LABEL = {"instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube"}


def _pick_lang(table: dict, langs) -> str:
    from .i18n import ALIASES
    for raw in langs or []:
        lang = str(raw or "").strip().lower().replace("_", "-")
        if not lang:
            continue
        parts = lang.split("-")
        for cand in (lang, ALIASES.get(lang), "-".join(parts[:2]), ALIASES.get("-".join(parts[:2])),
                     parts[0], ALIASES.get(parts[0])):
            if cand and cand in table:
                return cand
    return "en"


def gate_texts(campaign, langs) -> tuple:
    """(lang, texts) — translated follow instructions; admin creative when the link has no handle."""
    from .i18n import STRINGS_BY_PLATFORM, youtube_video_url
    platform, handle = campaign.platform, campaign.handle
    if handle:
        key = "youtube_video" if platform == "youtube" and youtube_video_url(campaign.video_url) else platform
        table = STRINGS_BY_PLATFORM.get(key) or STRINGS_BY_PLATFORM["instagram"]
        lang = _pick_lang(table, langs)
        return lang, {k: v.replace("{h}", handle) for k, v in table[lang].items()}
    base = _FALLBACK["youtube" if platform == "youtube" else "instagram"]
    return "en", {"step": f"Step 1 of 2 · {_PLATFORM_LABEL.get(platform, 'Instagram')}",
                  "title": campaign.headline or campaign.name, "body": campaign.body,
                  "cta": campaign.cta_text or "Follow", **base}


def gate_payload(exposure, langs) -> dict:
    from .i18n import RTL
    campaign = exposure.campaign
    lang, texts = gate_texts(campaign, langs)
    token = make_token(exposure)
    ts_key = ""
    if getattr(settings, "PROMOTED_TURNSTILE", True):
        ts_key = getattr(settings, "TURNSTILE_SITE_KEY", "") or ""
    return {
        "token": token,
        "campaign": campaign.pk,
        "platform": campaign.platform,
        "handle": campaign.handle,
        "image_url": campaign.image_url,
        "click_url": "/api/v1/gate/click/?" + _urlencode({"t": token}),
        "needs_username": campaign.platform in ("instagram", "tiktok") and bool(campaign.handle),
        "turnstile_site_key": ts_key,
        "clicked": exposure.clicked_at is not None,
        "lang": lang,
        "rtl": lang.split("-")[0] in RTL,
        "texts": texts,
    }


def _urlencode(d: dict) -> str:
    from urllib.parse import urlencode
    return urlencode(d)
