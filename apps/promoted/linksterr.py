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
import secrets
import time
from datetime import timedelta
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .models import PromotedCampaign, PromotedExposure, PromotedSyncState

logger = logging.getLogger(__name__)

PARTNER = "filesterr"
CAMPAIGNS_PATH = "/user-api/v1/partner/campaigns/"
EVENTS_PATH = "/user-api/v1/partner/events/"
NOTE = "linksterr:"
BATCH = 500
TIMEOUT = (5, 20)
CURSOR_KEY = "linksterr_events_cursor"
CURSOR_OVERLAP = timedelta(minutes=5)      # re-send a little; Linksterr ignores known event ids
LOCK_TTL = 10 * 60


class PartnerError(Exception):
    pass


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
        raise PartnerError(f"{method} {path} → HTTP {r.status_code}: {r.text[:300]}")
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
        "priority": max(1, min(100, int(r.get("priority") or 1))),
        "heat": r.get("heat") if r.get("heat") in PromotedCampaign.HEAT_WEIGHT else "normal",
        "heat_until": None,
        "period_start": parse_date(r["period_start"]) if r.get("period_start") else None,
        "period_end": parse_date(r["period_end"]) if r.get("period_end") else None,
    }


def mirror_campaigns(dry_run: bool = False) -> dict:
    """Create/update/close local copies so they match Linksterr. Idempotent."""
    remote = _request("GET", CAMPAIGNS_PATH).get("campaigns") or []
    out = {"created": [], "updated": [], "status": [], "ended": [], "skipped": []}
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


# ── push: exposure ledger → events ───────────────────────────────────────────
def exposure_events(e) -> list:
    """The events one exposure row stands for (ids are stable → safe to resend)."""
    cid = e.campaign.linksterr_id
    base = {"campaign": cid, "placement": e.placement, "country": e.country or "", "clean": bool(e.counted)}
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
    return out


def push_events(since=None, dry_run: bool = False) -> dict:
    """Send every exposure changed since the cursor; the cursor moves only after Linksterr accepts."""
    raw = PromotedSyncState.get(CURSOR_KEY)
    cursor = since or (parse_datetime(raw) if raw else None)
    qs = (PromotedExposure.objects.select_related("campaign")
          .filter(campaign__linksterr_id__isnull=False).order_by("updated_at", "pk"))
    if cursor:
        qs = qs.filter(updated_at__gte=cursor - CURSOR_OVERLAP)
    summary = {"exposures": 0, "events": 0, "accepted": 0, "duplicates": 0, "rejected": []}
    batch, last_at = [], None
    for e in qs.iterator(chunk_size=500):
        evs = exposure_events(e)
        summary["exposures"] += 1
        summary["events"] += len(evs)
        batch += evs
        last_at = e.updated_at
        if len(batch) >= BATCH:
            _send(batch, summary, dry_run)
            if not dry_run:
                PromotedSyncState.put(CURSOR_KEY, last_at.isoformat())
            batch = []
    if batch:
        _send(batch, summary, dry_run)
    if last_at and not dry_run:
        PromotedSyncState.put(CURSOR_KEY, last_at.isoformat())
    return summary


def _send(events: list, summary: dict, dry_run: bool) -> None:
    if dry_run:
        return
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
