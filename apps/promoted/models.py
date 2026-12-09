"""
apps/promoted — first-party "follow to continue" campaigns (ported from Linksterr's
gateway PromotedCampaign, owner 2026-12-09).

Who sees the gate (owner: "free istemiyorsa premium alacak, bu kadar simple"):
  * a visitor downloading a file whose uploader is NOT on a paid plan, and
  * a free/anonymous uploader before their share link is revealed,
unless the visitor/uploader is on a paid plan themselves. The gate offers two ways
through: follow the advertised account, or get Filesterr Premium.

Campaigns come from two places:
  * Linksterr — the hub. Every Linksterr campaign (Sterr Agency / Growsterr packages
    land there automatically, plus the ones opened in Linksterr's admin) is mirrored
    here by apps/promoted/linksterr.py over a signed partner API, and Filesterr's
    delivery totals are reported back to Linksterr tagged as partner "filesterr"
    (owner 2026-12-09: "reporting Linksterr'e, Filesterr üzerinden diye");
  * campaigns the owner opens by hand in this admin (source=manual, never reported).

Data rules (owner: "verileri daha düzgün toplamamız gerekecek"):
  * PromotedExposure is the per-device ledger: one row per (campaign, device), so a
    reload never double-counts an impression and every click/confirm is tied to a
    real exposure.
  * Counters only include clean traffic (no proxy/VPN/hosting); the ledger keeps
    everything with its flags so it can be re-analysed later.
  * Campaigns with history are never deleted — pause or end them.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone


class PromotedCampaign(models.Model):
    STATUS = (("draft", "Draft"), ("active", "Active"), ("paused", "Paused"), ("ended", "Ended"))
    PLATFORMS = (("instagram", "Instagram"), ("tiktok", "TikTok"), ("youtube", "YouTube"))
    PLACEMENTS = (("both", "Download page + after upload"),
                  ("download", "Download page only"),
                  ("upload", "After upload only"))
    SOURCES = (("manual", "Manual (Filesterr admin)"), ("linksterr", "Linksterr"))
    HEAT = (("cold", "Cold · ×0.25"), ("low", "Low · ×0.5"), ("normal", "Normal · ×1"),
            ("high", "High · ×3"), ("hot", "Hot · ×10"))
    HEAT_WEIGHT = {"cold": 0.25, "low": 0.5, "normal": 1.0, "high": 3.0, "hot": 10.0}

    name      = models.CharField(max_length=120)
    status    = models.CharField(max_length=10, choices=STATUS, default="draft", db_index=True)
    platform  = models.CharField(max_length=16, choices=PLATFORMS, default="instagram")
    cta_url   = models.URLField(max_length=500, help_text="Profile link, e.g. https://instagram.com/<handle>")
    video_url = models.URLField(max_length=500, blank=True, default="",
                                help_text="YouTube only: send visitors to this video instead of the channel.")
    # Creative — used as-is only when the profile link has no recognisable handle;
    # otherwise the gate uses the translated follow texts (apps/promoted/i18n.py).
    headline  = models.CharField(max_length=90, blank=True, default="")
    body      = models.CharField(max_length=160, blank=True, default="")
    cta_text  = models.CharField(max_length=40, default="Follow")
    image_url = models.URLField(max_length=500, blank=True, default="")

    # Targeting (same syntax as Linksterr: ISO2 and/or regions, "-XX" excludes, empty = world)
    countries          = models.CharField(max_length=400, blank=True, default="",
                                          help_text="e.g. EUROPE,-RU,US · ASIA · SPANISH — empty = everyone")
    priority_countries = models.CharField(max_length=400, blank=True, default="",
                                          help_text="Visitors from these go to this campaign first.")
    # owner 2026-12-09: language before geo — "klavye rusça → yapıştır, yoksa geoya bakarız" (apps/promoted/audience.py)
    priority_languages = models.CharField(max_length=120, blank=True, default="",
                                          help_text="Visitors whose keyboard or preferred language is one of these go "
                                                    "here first, wherever the IP is: ru,uk,be,kk · it · es · en. "
                                                    "Empty = countries only (e.g. a shop that ships to the US).")
    placements = models.CharField(max_length=10, choices=PLACEMENTS, default="both")
    priority   = models.PositiveSmallIntegerField(default=1, help_text="Weight within the same pool (1-100)")
    heat       = models.CharField(max_length=8, choices=HEAT, default="normal")
    heat_until = models.DateField(null=True, blank=True, help_text="Empty = no end; afterwards heat is Normal")

    period_start = models.DateField(null=True, blank=True)
    period_end   = models.DateField(null=True, blank=True, help_text="Empty = no end")
    paid_until   = models.DateField(null=True, blank=True)
    monthly_price_usd = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    source       = models.CharField(max_length=12, choices=SOURCES, default="manual", db_index=True)
    linksterr_id = models.PositiveIntegerField(null=True, blank=True, unique=True,
                                               help_text="Linksterr PromotedCampaign id this row mirrors")
    enabled_here = models.BooleanField(default=True,
                                       help_text="Untick to keep a Linksterr campaign off Filesterr only "
                                                 "(the sync never overrides this)")

    # Clean-traffic counters (written atomically by services.py)
    impressions    = models.BigIntegerField(default=0)
    clicks         = models.BigIntegerField(default=0)
    confirms       = models.BigIntegerField(default=0)
    premium_clicks = models.BigIntegerField(default=0, help_text='"Get Premium" chosen on this gate')

    notes      = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "promoted_campaigns"
        ordering = ["-created_at"]
        indexes  = [models.Index(fields=["status", "placements"])]

    def __str__(self):
        return f"{self.name} [{self.status}]"

    # ── targeting ────────────────────────────────────────────────────────────
    def matches_country(self, cc) -> bool:
        """cc = the IP country string, or an audience.Audience (IP + time zone country; a VPN IP is skipped when the
        time zone tells where the visitor is). Excluded if any of its countries is excluded."""
        from .audience import Audience
        from .regions import country_filters, matches_country
        if not isinstance(cc, Audience):
            return matches_country(self.countries, cc)
        places = cc.countries
        if not places:
            return matches_country(self.countries, "")
        include, exclude = country_filters(self.countries)
        return not (set(places) & exclude) and (not include or bool(set(places) & include))

    @property
    def has_country_targeting(self) -> bool:
        from .regions import country_filters
        include, exclude = country_filters(self.countries)
        return bool(include or exclude)

    def priority_rank(self, cc) -> int:
        """How strongly this campaign wants the visitor (same as Linksterr): 3 = keyboard layout in
        priority_languages · 2 = preferred language in it (not English) · 1 = English preferred language in it, or a
        priority country (IP / time zone) · 0 = not a priority visitor. cc = country string or audience.Audience."""
        from .audience import as_audience, parse_languages
        aud = as_audience(cc)
        langs = parse_languages(self.priority_languages)
        if langs:
            if aud.kb and aud.kb in langs:
                return 3
            if aud.lang and aud.lang in langs:
                return 1 if aud.lang == "en" else 2
        if (self.priority_countries or "").strip() and aud.in_geo(self.priority_countries):
            return 1
        return 0

    def is_priority_for(self, cc) -> bool:
        return self.priority_rank(cc) > 0

    def heat_now(self, today=None) -> str:
        if self.heat_until and (today or timezone.now().date()) > self.heat_until:
            return "normal"
        return self.heat or "normal"

    def weight(self, today=None) -> float:
        return max(0.01, float(max(1, int(self.priority or 1))) * self.HEAT_WEIGHT.get(self.heat_now(today), 1.0))

    def serves(self, placement: str) -> bool:
        return self.placements in ("both", placement)

    def is_live(self, today=None) -> bool:
        today = today or timezone.now().date()
        if self.status != "active":
            return False
        if self.period_start and today < self.period_start:
            return False
        if self.period_end and today > self.period_end:
            return False
        return True

    # ── creative helpers ─────────────────────────────────────────────────────
    @property
    def handle(self) -> str:
        from .i18n import handle_for
        return handle_for(self.platform, self.cta_url)

    def destination(self) -> str:
        """Where "Follow" sends the visitor (YouTube: the chosen video, if any)."""
        if self.platform == "youtube" and self.video_url:
            from .i18n import youtube_video_url
            return youtube_video_url(self.video_url) or self.cta_url
        return self.cta_url

    # ── status changes (one entry point; logged for the agency sync + analysis) ──
    def set_status(self, new_status: str, note: str = "", at=None) -> bool:
        """paused → active pushes period_end/paid_until forward by the paused days."""
        if new_status == self.status:
            return False
        at = at or timezone.now()
        old, extended = self.status, 0
        if old == "paused" and new_status == "active":
            last = self.status_log.filter(to_status="paused").order_by("-at", "-id").first()
            if last is not None:
                extended = max(0, (at.date() - last.at.date()).days)
                if extended:
                    from datetime import timedelta
                    if self.period_end:
                        self.period_end += timedelta(days=extended)
                    if self.paid_until:
                        self.paid_until += timedelta(days=extended)
        self.status = new_status
        self.save(update_fields=["status", "period_end", "paid_until", "updated_at"])
        PromotedCampaignStatusLog.objects.create(campaign=self, from_status=old, to_status=new_status,
                                                 at=at, note=(note or "")[:200], days_extended=extended)
        return True

    def delete(self, *args, **kwargs):
        if self.pk and (self.impressions or self.clicks or self.confirms or self.exposures.exists()):
            raise models.ProtectedError(
                "Campaigns with history are never deleted — pause or end them instead.", {self})
        return super().delete(*args, **kwargs)

    @property
    def ctr(self) -> float:
        return (self.clicks / self.impressions * 100) if self.impressions else 0.0

    @property
    def confirm_rate(self) -> float:
        return (self.confirms / self.clicks * 100) if self.clicks else 0.0


class PromotedCampaignStatusLog(models.Model):
    campaign      = models.ForeignKey(PromotedCampaign, on_delete=models.CASCADE, related_name="status_log")
    from_status   = models.CharField(max_length=10)
    to_status     = models.CharField(max_length=10)
    at            = models.DateTimeField(default=timezone.now, db_index=True)
    note          = models.CharField(max_length=200, blank=True, default="")
    days_extended = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "promoted_campaign_status_log"
        ordering = ["-at", "-id"]


class PromotedDailyStat(models.Model):
    """Campaign × UTC day × country × placement — clean traffic only. Rows are never deleted."""
    campaign       = models.ForeignKey(PromotedCampaign, on_delete=models.CASCADE, related_name="daily")
    date           = models.DateField(db_index=True)
    country        = models.CharField(max_length=2, blank=True, default="")
    placement      = models.CharField(max_length=10, default="download")
    impressions    = models.BigIntegerField(default=0)
    clicks         = models.BigIntegerField(default=0)
    confirms       = models.BigIntegerField(default=0)
    premium_clicks = models.BigIntegerField(default=0)
    # Return signal (Linksterr, owner 2026-11-01): seconds between leaving for the
    # profile and coming back. <3 s → bounced, ≥8 s → probably followed. An estimate.
    returns      = models.BigIntegerField(default=0)
    back_bounce  = models.BigIntegerField(default=0)
    back_likely  = models.BigIntegerField(default=0)
    away_sec_sum = models.BigIntegerField(default=0)

    class Meta:
        db_table = "promoted_daily_stats"
        unique_together = [("campaign", "date", "country", "placement")]
        ordering = ["-date"]


class PromotedExposure(models.Model):
    """One row per (campaign, device): what this device was shown and what it did."""
    campaign  = models.ForeignKey(PromotedCampaign, on_delete=models.PROTECT, related_name="exposures")
    device    = models.CharField(max_length=64, db_index=True)
    placement = models.CharField(max_length=10)
    file      = models.ForeignKey("files.File", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="promoted_exposures")
    user      = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="promoted_exposures")
    country    = models.CharField(max_length=2, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    is_proxy   = models.BooleanField(default=False)
    is_vpn     = models.BooleanField(default=False)
    is_hosting = models.BooleanField(default=False)
    counted    = models.BooleanField(default=False, help_text="Clean traffic → included in the counters")

    first_shown_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_shown_at  = models.DateTimeField(default=timezone.now)
    shows          = models.PositiveIntegerField(default=1)

    clicked_at   = models.DateTimeField(null=True, blank=True)
    clicks       = models.PositiveIntegerField(default=0)
    back_sec     = models.PositiveSmallIntegerField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    confirm_counted = models.BooleanField(default=False)
    username     = models.CharField(max_length=40, blank=True, default="")
    typing       = models.CharField(max_length=40, blank=True, default="",
                                    help_text="keystrokes.ms.pasted — how the username was entered")
    turnstile    = models.CharField(max_length=8, blank=True, default="", help_text="ok | fail | skip")
    premium_clicked_at = models.DateTimeField(null=True, blank=True)
    # Visible seconds on the download page since the gate was shown (FollowGate beacon). Linksterr counts an
    # uploader's visitor only with dwell >= 5 s or an early Follow tap. One value per UTC day (dwell_at's day).
    dwell_sec = models.PositiveSmallIntegerField(null=True, blank=True)
    dwell_at  = models.DateTimeField(null=True, blank=True)
    # Browser signals the offer used (apps/promoted/audience.py): lang, kb, tz, tzc. Order only, never pay.
    audience  = models.JSONField(null=True, blank=True)
    # Bumped on every change (services.py sets it explicitly — queryset.update() skips auto_now);
    # apps/promoted/linksterr.py pushes rows changed since its cursor to Linksterr.
    updated_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = "promoted_exposures"
        unique_together = [("campaign", "device")]
        indexes = [models.Index(fields=["device", "confirmed_at"])]

    def __str__(self):
        return f"{self.campaign_id}/{self.device[:8]} {self.placement}"


class PromotedSyncState(models.Model):
    """Small key/value store for the Linksterr sync (e.g. the event push cursor)."""
    key        = models.CharField(max_length=40, unique=True)
    value      = models.CharField(max_length=64, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "promoted_sync_state"

    @classmethod
    def get(cls, key: str, default: str = "") -> str:
        row = cls.objects.filter(key=key).first()
        return row.value if row else default

    @classmethod
    def put(cls, key: str, value: str) -> None:
        cls.objects.update_or_create(key=key, defaults={"value": value})


class PartnerIdMap(models.Model):
    """Pseudonymous id we sent Linksterr (HMAC, see linksterr.partner_id) → our own object, so pulled
    earnings rows can be joined back to a user / file. Written when an event carrying the id is pushed."""
    KINDS = (("owner", "Owner"), ("file", "File"))
    kind      = models.CharField(max_length=8, choices=KINDS)
    hash      = models.CharField(max_length=32, unique=True)
    object_id = models.CharField(max_length=64)

    class Meta:
        db_table = "promoted_partner_id_map"

    def __str__(self):
        return f"{self.kind}:{self.hash[:8]}"


class UploaderEarning(models.Model):
    """Uploader earnings computed by Linksterr (GET partner/earnings/?date=), mirrored here.

    Upsert key = Linksterr's row key. Only final rows belong in a balance (a shown amount never goes back);
    non-final rows are "pending" and may change or disappear until Linksterr finalises the day (day + 2).
    While `live` is false (shadow mode) nothing is shown to users and nothing is paid."""
    date       = models.DateField(db_index=True)
    owner_hash = models.CharField(max_length=32)
    file_hash  = models.CharField(max_length=32, blank=True, default="")
    country    = models.CharField(max_length=2, blank=True, default="")
    campaign   = models.PositiveIntegerField()              # Linksterr campaign id
    premium    = models.BooleanField(default=False)

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="uploader_earnings")
    file  = models.ForeignKey("files.File", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="uploader_earnings")
    card_id    = models.PositiveIntegerField(null=True, blank=True)
    visitors   = models.PositiveIntegerField(default=0)
    taps       = models.PositiveIntegerField(default=0)
    follows    = models.DecimalField(max_digits=12, decimal_places=4, default=0)
    amount_usd = models.DecimalField(max_digits=14, decimal_places=6, default=0)
    final      = models.BooleanField(default=False, db_index=True)
    live       = models.BooleanField(default=False)
    synced_at  = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "promoted_uploader_earnings"
        unique_together = [("date", "owner_hash", "file_hash", "country", "campaign", "premium")]
        indexes = [models.Index(fields=["owner", "date"])]

    def __str__(self):
        return f"{self.date} {self.owner_hash[:8]} ${self.amount_usd}"
