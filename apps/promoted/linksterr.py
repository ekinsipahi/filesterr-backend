"""
apps/promoted/linksterr.py — Filesterr ⇄ Linksterr partner API (owner 2026-12-09).

Linksterr is the hub: every campaign lives there (Sterr Agency / Growsterr packages are
opened there automatically), and every follow-gate event from every product is reported
there so it knows exactly which product and placement each follow came from.

  pull:  GET  {LINKSTERR_PARTNER_URL}/user-api/v1/partner/campaigns/  → mirror into PromotedCampaign
  push:  POST {LINKSTERR_PARTNER_URL}/user-api/v1/partner/events/     ← exposure ledger as events

Security (spec: Linksterr docs/PARTNER_API.md):
  * one secret per product (LINKSTERR_PARTNER_SECRET here = PARTNER_SECRET_FILESTERR there),
    never shipped to a browser; empty → the sync is off (fails closed);
  * every request is signed: HMAC-SHA256 over
        "<unix ts>\\n<nonce>\\n<METHOD>\\n<path>\\n<sha256(body)>"
    sent as X-Sterr-Partner / X-Sterr-Timestamp / X-Sterr-Nonce / X-Sterr-Signature: v1=<hex>;
    Linksterr rejects a clock skew over 5 minutes and any reused nonce;
  * HTTPS only outside DEBUG; events carry stable ids ("fx<exposure>:<type>") so a retry
    is harmless;
  * only gate data leaves: campaign, type, time, placement, country, clean flag, seconds
    away, the username typed into the gate, Turnstile result. No IP, no device id, no file.
"""
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .audience import clean_languages, save_blocked
from .models import PartnerIdMap, PromotedCampaign, PromotedExposure, PromotedSyncState, UploaderEarning

logger = logging.getLogger(__name__)

PARTNER = "filesterr"
CAMPAIGNS_PATH = "/user-api/v1/partner/campaigns/"
EVENTS_PATH = "/user-api/v1/partner/events/"
RATES_PATH = "/user-api/v1/partner/rates/"
EARNINGS_PATH = "/user-api/v1/partner/earnings/"   # ?date= is part of the signed path (Linksterr signs path+query)
MIN_DWELL_SEC = 5          # Linksterr rates.min_dwell_sec — a shorter dwell is not sent (it would count as none anyway)
EARNING_PLANS = {"free", "premium", "pro", "promax"}
EARNINGS_DAYS = 90         # Linksterr serves the last 90 days
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
NOTE = "linksterr:"
BATCH = 500
TIMEOUT = (5, 20)
CURSOR_KEY = "linksterr_events_cursor"
CURSOR_OVERLAP = timedelta(minutes=5)      # re-send a little; Linksterr ignores known event ids
# Uploader earnings went live here before Linksterr deployed its side: see _repush_once_after_linksterr_upgrade.
REPUSH_FROM = datetime(2026, 12, 9, 16, 30, tzinfo=dt_timezone.utc)
REPUSH_DONE_KEY = "linksterr_enrich_repush"
LOCK_TTL = 10 * 60


class PartnerError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _base() -> str:
    return (getattr(settings, "LINKSTERR_PARTNER_URL", "") or "").strip().rstrip("/")


def _secret() -> str:
    s = (getattr(settings, "LINKSTERR_PARTNER_SECRET", "") or "").strip()
    return s if len(s) >= 32 else ""        # a short secret is treated as no secret


def enabled() -> bool:
    base = _base()
    if not base or not _secret():
        return False
    return settings.DEBUG or urlparse(base).scheme == "https"


def canonical(ts: str, nonce: str, method: str, path: str, body: bytes) -> bytes:
    return "\n".join([ts, nonce, method.upper(), path, hashlib.sha256(body or b"").hexdigest()]).encode()


def sign_headers(method: str, path: str, body: bytes = b"", secret: str = None, now: float = None) -> dict:
    secret = secret if secret is not None else _secret()
    ts = str(int(now if now is not None else time.time()))
    nonce = secrets.token_hex(16)
    sig = hmac.new(secret.encode(), canonical(ts, nonce, method, path, body), hashlib.sha256).hexdigest()
    return {"X-Sterr-Partner": PARTNER, "X-Sterr-Timestamp": ts, "X-Sterr-Nonce": nonce,
            "X-Sterr-Signature": f"v1={sig}"}


def _request(method: str, path: str, payload=None) -> dict:
    if not enabled():
        raise PartnerError("Linksterr partner sync is not configured (LINKSTERR_PARTNER_URL/SECRET)")
    body = json.dumps(payload, separators=(",", ":")).encode() if payload is not None else b""
    headers = sign_headers(method, path, body)
    if payload is not None:
        headers["Content-Type"] = "application/json"
    r = requests.request(method, _base() + path, data=body or None, headers=headers, timeout=TIMEOUT,
                         allow_redirects=False)
    if r.status_code >= 300:
        raise PartnerError(f"{method} {path} → HTTP {r.status_code}: {r.text[:300]}", status=r.status_code)
    return r.json()


def _locked(name: str):
    """Decorator-free lock: returns True if we got it (one run at a time across workers)."""
    return cache.add(f"promoted-linksterr-lock:{name}", 1, LOCK_TTL)


def _unlock(name: str):
    cache.delete(f"promoted-linksterr-lock:{name}")


# ── pull: mirror Linksterr campaigns ─────────────────────────────────────────
_PLATFORMS = {p for p, _ in PromotedCampaign.PLATFORMS}
_STATUSES = {s for s, _ in PromotedCampaign.STATUS}


def _fields(r: dict) -> dict:
    platform = (r.get("platform") or "instagram").lower()
    return {
        "name": str(r.get("name") or f"Linksterr #{r['id']}")[:120],
        "platform": platform if platform in _PLATFORMS else "instagram",
        "cta_url": str(r.get("cta_url") or "")[:500],
        "video_url": str(r.get("video_url") or "")[:500],
        "headline": str(r.get("headline") or "")[:90],
        "body": str(r.get("body") or "")[:160],
        "cta_text": str(r.get("cta_text") or "Follow")[:40],
        "image_url": str(r.get("image_url") or "")[:500],
        "countries": str(r.get("countries") or "")[:400],
        "priority_countries": str(r.get("priority_countries") or "")[:400],
        "priority_languages": clean_languages(r.get("priority_languages")),
        "priority": max(1, min(100, int(r.get("priority") or 1))),
        "heat": r.get("heat") if r.get("heat") in PromotedCampaign.HEAT_WEIGHT else "normal",
        "heat_until": None,
        "period_start": parse_date(r["period_start"]) if r.get("period_start") else None,
        "period_end": parse_date(r["period_end"]) if r.get("period_end") else None,
    }


def mirror_campaigns(dry_run: bool = False) -> dict:
    """Create/update/close local copies so they match Linksterr. Idempotent."""
    answer = _request("GET", CAMPAIGNS_PATH)
    if not isinstance(answer, dict):
        raise PartnerError("campaigns: the answer is not an object")
    remote = answer.get("campaigns") or []
    out = {"created": [], "updated": [], "status": [], "ended": [], "skipped": [], "blocked": {}}
    if not dry_run and "blocked_platforms" in answer:   # where Instagram / TikTok don't open (audience.py)
        out["blocked"] = save_blocked(answer["blocked_platforms"])
    listed = set()
    for r in remote:
        try:
            rid = int(r["id"])
            want = r.get("status") if r.get("status") in _STATUSES else "ended"
            fields = _fields(r)
        except (KeyError, TypeError, ValueError) as e:
            out["skipped"].append({"row": str(r)[:120], "why": str(e)})
            continue
        if urlparse(fields["cta_url"]).scheme not in ("http", "https"):
            out["skipped"].append({"linksterr": rid, "why": "cta_url is not http(s)"})
            continue
        listed.add(rid)
        c = PromotedCampaign.objects.filter(linksterr_id=rid).first()
        if c is None:
            if want != "active":
                continue                                  # nothing to mirror until it runs
            out["created"].append(rid)
            if not dry_run:
                c = PromotedCampaign.objects.create(linksterr_id=rid, source="linksterr", status="draft",
                                                    notes=f"Mirrored from Linksterr campaign #{rid}.", **fields)
                c.set_status("active", note=f"{NOTE} opened (#{rid})")
            continue
        if c.status != want:
            out["status"].append({"linksterr": rid, "from": c.status, "to": want})
            if not dry_run:
                c.set_status(want, note=f"{NOTE} #{rid} is {want} on Linksterr")
        changed = {k: v for k, v in fields.items() if getattr(c, k) != v}
        if changed:
            out["updated"].append({"linksterr": rid, "fields": sorted(changed)})
            if not dry_run:
                for k, v in changed.items():
                    setattr(c, k, v)
                c.save(update_fields=[*changed, "updated_at"])
    for c in PromotedCampaign.objects.filter(source="linksterr").exclude(status="ended").exclude(
            linksterr_id__in=listed):
        out["ended"].append(c.linksterr_id)
        if not dry_run:
            c.set_status("ended", note=f"{NOTE} #{c.linksterr_id} no longer listed by Linksterr")
    return out


def run_mirror() -> dict | None:
    if not enabled() or not _locked("mirror"):
        return None
    try:
        return mirror_campaigns()
    finally:
        _unlock("mirror")


# ── pseudonymous ids (uploader earnings) ─────────────────────────────────────
def _salt() -> str:
    """Key for the pseudonymous partner ids: FILESTERR_ID_SALT when set, otherwise derived from SECRET_KEY
    (already secret and stable on Render), so uploader earnings need no extra env. Never logged or sent.
    Changing the key changes every id; PartnerIdMap still maps rows pulled under the old one."""
    explicit = (getattr(settings, "FILESTERR_ID_SALT", "") or "").strip()
    if explicit:
        return explicit
    try:
        secret = settings.SECRET_KEY or ""
    except ImproperlyConfigured:                # Django refuses an empty SECRET_KEY on read
        secret = ""
    if not secret:
        return ""
    return hmac.new(secret.encode(), b"filesterr/partner-id-salt/v1", hashlib.sha256).hexdigest()


def partner_id(kind: str, value) -> str:
    """32 lowercase hex = HMAC-SHA256(_salt(), "kind:value"). Linksterr can compare these ids but
    never reverse them; '' without a salt or a value. The salt never leaves this server."""
    salt = _salt()
    if not salt or value in (None, ""):
        return ""
    return hmac.new(salt.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:32]


def earning_owner(e):
    """The uploader who earns from this exposure, or None: upload gate, file without an account owner,
    or the owner looking at their own file (logged in, or the browser that uploaded it)."""
    f = e.file
    if e.placement != "download" or f is None or not f.owner_id:
        return None
    if e.user_id and e.user_id == f.owner_id:
        return None
    if f.uploader_device and f.uploader_device == e.device:
        return None
    return f.owner


def identity_fields(e) -> dict:
    """owner/file/device/ip/plan — identical on every event of one exposure (Linksterr groups by them).
    The IP id is keyed with the impression's UTC day, so it changes daily and cannot track anyone."""
    if not _salt():
        return {}
    owner = earning_owner(e)
    plan = (getattr(owner, "plan", "") or "") if owner else ""
    day = e.first_shown_at.astimezone(dt_timezone.utc).date().isoformat()
    return {
        "owner": partner_id("owner", owner.pk) if owner else "",
        "file": partner_id("file", e.file_id) if owner else "",
        "device": partner_id("device", e.device),
        "ip": partner_id("ip", f"{day}:{e.ip_address}") if e.ip_address else "",
        "plan": plan if plan in EARNING_PLANS else "",
    }


# ── push: exposure ledger → events ───────────────────────────────────────────
def exposure_events(e) -> list:
    """The events one exposure row stands for (ids are stable → safe to resend)."""
    cid = e.campaign.linksterr_id
    base = {"campaign": cid, "placement": e.placement, "country": e.country or "", "clean": bool(e.counted),
            **identity_fields(e)}
    out = [{"id": f"fx{e.pk}:impression", "type": "impression", "at": e.first_shown_at.isoformat(), **base}]
    if e.clicked_at:
        out.append({"id": f"fx{e.pk}:click", "type": "click", "at": e.clicked_at.isoformat(), **base})
    if e.back_sec is not None:
        at = (e.clicked_at or e.first_shown_at) + timedelta(seconds=e.back_sec)
        out.append({"id": f"fx{e.pk}:back", "type": "back", "at": at.isoformat(), "seconds": e.back_sec, **base})
    if e.confirmed_at:
        out.append({"id": f"fx{e.pk}:confirm", "type": "confirm", "at": e.confirmed_at.isoformat(),
                    "username": e.username, "turnstile": e.turnstile, **base,
                    "clean": bool(e.confirm_counted)})
    if e.premium_clicked_at:
        out.append({"id": f"fx{e.pk}:premium", "type": "premium", "at": e.premium_clicked_at.isoformat(), **base})
    if e.dwell_at and (e.dwell_sec or 0) >= MIN_DWELL_SEC:
        day = e.dwell_at.astimezone(dt_timezone.utc).date().isoformat()
        out.append({"id": f"fx{e.pk}:dwell:{day}", "type": "dwell", "at": e.dwell_at.isoformat(),
                    "seconds": min(3600, int(e.dwell_sec)), **base})
    return out


def _remember_ids(exposures: list) -> None:
    """hash → our id for the owners/files these events name, so pulled earnings can be joined back."""
    rows = {}
    for e in exposures:
        owner = earning_owner(e)
        if owner is None:
            continue
        rows[partner_id("owner", owner.pk)] = ("owner", str(owner.pk))
        rows[partner_id("file", e.file_id)] = ("file", str(e.file_id))
    rows.pop("", None)
    if rows:
        PartnerIdMap.objects.bulk_create(
            [PartnerIdMap(hash=h, kind=k, object_id=o) for h, (k, o) in rows.items()], ignore_conflicts=True)


def push_events(since=None, dry_run: bool = False) -> dict:
    """Send every exposure changed since the cursor; the cursor moves only after Linksterr accepts."""
    raw = PromotedSyncState.get(CURSOR_KEY)
    cursor = since or (parse_datetime(raw) if raw else None)
    qs = (PromotedExposure.objects.select_related("campaign", "file", "file__owner")
          .filter(campaign__linksterr_id__isnull=False).order_by("updated_at", "pk"))
    if cursor:
        qs = qs.filter(updated_at__gte=cursor - CURSOR_OVERLAP)
    summary = {"exposures": 0, "events": 0, "accepted": 0, "duplicates": 0, "rejected": []}
    batch, exps, last_at = [], [], None
    for e in qs.iterator(chunk_size=500):
        evs = exposure_events(e)
        summary["exposures"] += 1
        summary["events"] += len(evs)
        batch += evs
        exps.append(e)
        last_at = e.updated_at
        if len(batch) >= BATCH:
            _send(batch, summary, dry_run, exps)
            if not dry_run:
                PromotedSyncState.put(CURSOR_KEY, last_at.isoformat())
            batch, exps = [], []
    if batch:
        _send(batch, summary, dry_run, exps)
    if last_at and not dry_run:
        PromotedSyncState.put(CURSOR_KEY, last_at.isoformat())
    return summary


def _send(events: list, summary: dict, dry_run: bool, exposures=()) -> None:
    if dry_run:
        return
    if _salt():
        _remember_ids(list(exposures))      # before sending: a row can never come back unmapped
    res = _request("POST", EVENTS_PATH, {"events": events})
    summary["accepted"] += int(res.get("accepted") or 0)
    summary["duplicates"] += int(res.get("duplicates") or 0)
    rejected = res.get("rejected") or []
    if rejected:
        logger.warning("[LINKSTERR] %d event(s) rejected: %s", len(rejected), rejected[:5])
        summary["rejected"] += rejected[:20]


def run_push() -> dict | None:
    if not enabled() or not _locked("push"):
        return None
    try:
        return push_events()
    finally:
        _unlock("push")


# ── pull: uploader earnings computed by Linksterr ────────────────────────────
def _hex(v) -> str:
    v = (v or "").strip().lower() if isinstance(v, str) else ""
    return v if _HEX32.match(v) else ""


def _dec(v) -> Decimal:
    try:
        d = Decimal(str(v))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(0)
    return d if d.is_finite() and d > 0 else Decimal(0)


def _int(v) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


def earnings_dates(today=None) -> list:
    """Today, yesterday and the day before (it turns final at day + 2), plus any day still pending here."""
    today = today or timezone.now().astimezone(dt_timezone.utc).date()
    days = {today - timedelta(days=i) for i in range(3)}
    since = today - timedelta(days=EARNINGS_DAYS - 1)
    days |= set(UploaderEarning.objects.filter(final=False, date__gte=since)
                .values_list("date", flat=True).distinct())
    return sorted(days)


def store_earnings_day(day, rows: list, final: bool, live: bool) -> dict:
    """Mirror one day. A final day already stored is never rewritten; on a pending day, rows Linksterr no
    longer returns are deleted. Rows without an owner (amount 0) are not stored."""
    out = {"stored": 0, "deleted": 0, "skipped": 0}
    if UploaderEarning.objects.filter(date=day, final=True).exists():
        out["skipped"] = len(rows)
        return out
    from apps.files.models import File
    from django.contrib.auth import get_user_model
    clean = []
    for r in rows:
        owner = _hex(r.get("owner"))
        try:
            campaign = int(r.get("campaign"))
        except (TypeError, ValueError):
            campaign = 0
        if not owner or campaign <= 0:
            out["skipped"] += 1
            continue
        clean.append((owner, _hex(r.get("file")), r, campaign))
    ids = dict(PartnerIdMap.objects.filter(hash__in={h for o, f, _, _ in clean for h in (o, f) if h})
               .values_list("hash", "object_id"))
    users = {str(pk) for pk in get_user_model().objects.filter(
        pk__in=[ids[o] for o, _, _, _ in clean if o in ids]).values_list("pk", flat=True)}
    files = {str(pk) for pk in File.objects.filter(
        pk__in=[ids[f] for _, f, _, _ in clean if f in ids]).values_list("pk", flat=True)}
    keep = []
    with transaction.atomic():
        for owner, fhash, r, campaign in clean:
            card = r.get("card_id")
            obj, _ = UploaderEarning.objects.update_or_create(
                date=day, owner_hash=owner, file_hash=fhash,
                country=str(r.get("country") or "")[:2].upper(), campaign=campaign, premium=bool(r.get("premium")),
                defaults={
                    "owner_id": ids.get(owner) if ids.get(owner) in users else None,
                    "file_id": ids.get(fhash) if ids.get(fhash) in files else None,
                    "card_id": card if isinstance(card, int) and card > 0 else None,
                    "visitors": _int(r.get("visitors")), "taps": _int(r.get("taps")),
                    "follows": _dec(r.get("follows")), "amount_usd": _dec(r.get("amount_usd")),
                    "final": final, "live": live,
                })
            keep.append(obj.pk)
        out["deleted"] = UploaderEarning.objects.filter(date=day).exclude(pk__in=keep).delete()[0]
    out["stored"] = len(keep)
    return out


def pull_earnings(dates=None, dry_run: bool = False) -> dict:
    summary = {"days": [], "rows": 0, "stored": 0, "deleted": 0, "live": None}
    for day in dates or earnings_dates():
        res = _request("GET", f"{EARNINGS_PATH}?date={day.isoformat()}")
        rows = res.get("rows") or []
        final, live = bool(res.get("final")), bool(res.get("live"))
        summary["days"].append(f"{day.isoformat()}{' final' if final else ''}")
        summary["rows"] += len(rows)
        summary["live"] = live
        if not dry_run:
            r = store_earnings_day(day, rows, final, live)
            summary["stored"] += r["stored"]
            summary["deleted"] += r["deleted"]
    return summary


def _repush_once_after_linksterr_upgrade() -> None:
    """Between Filesterr's earnings deploy and Linksterr's, Linksterr's old code stored events without the
    pseudonymous ids and rejected "dwell". Its new code lets a resent event (same id) fill those empty fields and
    never changes a stored value. A successful earnings pull proves the new code is live: rewind the push cursor
    once, so the next scheduled push resends that window. Holds the push lock so a running push can't overwrite it."""
    if PromotedSyncState.get(REPUSH_DONE_KEY) or not _locked("push"):
        return                                   # done already, or a push is running: retried next hour
    try:
        raw = PromotedSyncState.get(CURSOR_KEY)
        current = parse_datetime(raw) if raw else None
        if current is not None and current > REPUSH_FROM:
            PromotedSyncState.put(CURSOR_KEY, REPUSH_FROM.isoformat())
        PromotedSyncState.put(REPUSH_DONE_KEY, timezone.now().isoformat())
        logger.info("[LINKSTERR] earnings live on Linksterr: events since %s will be resent", REPUSH_FROM.isoformat())
    finally:
        _unlock("push")


# ── rates: the only source for earnings numbers shown on the site ────────────
RATES_PREFIX = "rates:"


def refresh_rates() -> dict:
    """GET partner/rates/ → validated copies in PromotedSyncState (survives restarts; read by the public rates API).
    Marketing copy ("Premium earns 1.8×") is computed from these, never hard-coded."""
    res = _request("GET", RATES_PATH)
    out = {}
    pm = _dec(res.get("premium_multiplier"))
    if Decimal("1") <= pm <= Decimal("10"):
        out["premium_multiplier"] = format(pm.normalize(), "f")
    for key, lo, hi in (("min_dwell_sec", 0, 600), ("max_devices_per_ip", 1, 1000), ("final_after_days", 0, 30)):
        v = res.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
            out[key] = str(v)
    since = res.get("pay_since")
    out["pay_since"] = since if isinstance(since, str) and parse_date(since) else ""
    out["live"] = "1" if res.get("live") is True else "0"
    out["fetched_at"] = timezone.now().isoformat()
    for k, v in out.items():
        PromotedSyncState.put(RATES_PREFIX + k, v)
    return out


def stored_rates() -> dict:
    """Last rates Linksterr sent, typed; {} if never fetched (the site then shows no numbers)."""
    rows = dict(PromotedSyncState.objects.filter(key__startswith=RATES_PREFIX).values_list("key", "value"))
    raw = {k[len(RATES_PREFIX):]: v for k, v in rows.items()}
    if not raw.get("fetched_at"):
        return {}
    out = {"live": raw.get("live") == "1", "pay_since": raw.get("pay_since") or None,
           "fetched_at": raw["fetched_at"]}
    if raw.get("premium_multiplier"):
        out["premium_multiplier"] = raw["premium_multiplier"]
    for key in ("min_dwell_sec", "max_devices_per_ip", "final_after_days"):
        if raw.get(key, "").isdigit():
            out[key] = int(raw[key])
    return out


def run_earnings() -> dict | None:
    """Scheduled pull. A 404 means Linksterr has not deployed the earnings endpoint yet: nothing to do."""
    if not enabled() or not _salt() or not _locked("earnings"):
        return None
    try:
        out = pull_earnings()
        _repush_once_after_linksterr_upgrade()
        try:
            refresh_rates()
        except (PartnerError, requests.RequestException, ValueError) as exc:
            logger.warning("[LINKSTERR] rates refresh failed: %s", exc)
        return out
    except PartnerError as exc:
        if exc.status == 404:
            logger.info("[LINKSTERR] earnings endpoint not available yet (404)")
            return None
        raise
    finally:
        _unlock("earnings")
