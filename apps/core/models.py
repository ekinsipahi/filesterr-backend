import uuid
from django.db import models


class TimeStampedModel(models.Model):
    """created_at / updated_at her modelde otomatik."""
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class DeviceFingerprint(UUIDModel, TimeStampedModel):
    """
    Persistent device record. Created on first contact, updated on each visit.
    Used by: visitor service, abuse prevention, ads CPM scoring, file ownership.
    One user can have many fingerprints (different browsers/devices).
    """

    class DeviceType(models.TextChoices):
        DESKTOP = 'desktop', 'Desktop'
        MOBILE  = 'mobile',  'Mobile'
        TABLET  = 'tablet',  'Tablet'
        BOT     = 'bot',     'Bot'
        UNKNOWN = 'unknown', 'Unknown'

    # Identity
    fp_hash    = models.CharField(max_length=64, unique=True, db_index=True)
    visitor_id = models.UUIDField(unique=True, default=uuid.uuid4, db_index=True)

    # Request signals (from first contact, updated on change)
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.TextField(blank=True, null=True)
    ua_browser = models.CharField(max_length=64, blank=True, null=True)
    ua_os      = models.CharField(max_length=64, blank=True, null=True)
    ua_device  = models.CharField(
        max_length=16,
        choices=DeviceType.choices,
        default=DeviceType.UNKNOWN,
    )

    # Linked account — set when anon user registers and claims their uploads
    user = models.ForeignKey(
        'users.User',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='fingerprints',
    )

    # Bot / proxy detection
    is_bot     = models.BooleanField(default=False, db_index=True)
    is_proxy   = models.BooleanField(default=False)
    risk_score = models.PositiveSmallIntegerField(default=0)  # 0–100

    # Status
    is_blocked = models.BooleanField(default=False, db_index=True)

    # Activity counters (for quick reads without aggregation)
    seen_count   = models.PositiveBigIntegerField(default=1)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'device_fingerprints'
        indexes  = [
            models.Index(fields=['user']),
            models.Index(fields=['is_blocked', 'is_bot']),
        ]

    def __str__(self):
        label = self.user.email if self.user_id else 'anonymous'
        return f'{self.fp_hash[:12]}… [{self.ua_device}] {label}'


class MediaFireAccount(UUIDModel, TimeStampedModel):
    """
    A MediaFire account used to store files for anonymous/free plan users.
    Credentials come from MEDIAFIRE_ACCOUNTS env var and are synced here on deploy.
    Each account has its own app_id/api_key (registered separately on MediaFire Dev Portal).
    Dynamic state (session token, used bytes) is tracked in this model.
    """
    email    = models.EmailField(unique=True)
    password = models.CharField(max_length=256)

    # Per-account app credentials (each account is a separate MediaFire app registration)
    app_id  = models.CharField(max_length=64)
    api_key = models.CharField(max_length=256)

    # Cached session token — refreshed automatically before expiry
    session_token            = models.CharField(max_length=512, blank=True, null=True)
    session_token_expires_at = models.DateTimeField(null=True, blank=True)

    # Storage tracking (updated on upload/delete)
    used_bytes          = models.PositiveBigIntegerField(default=0)
    storage_limit_bytes = models.PositiveBigIntegerField(default=10 * 1024 ** 3)  # 10 GB

    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = 'mediafire_accounts'

    def __str__(self):
        return self.email

    @property
    def available_bytes(self) -> int:
        return max(0, self.storage_limit_bytes - self.used_bytes)


class R2OpsCounter(models.Model):
    """Persistent monthly R2 Class A ops counter. Replaces unreliable cache.incr()."""
    year_month = models.CharField(max_length=7, unique=True, db_index=True)  # "2026-06"
    ops        = models.PositiveBigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'r2_ops_counters'

    def __str__(self):
        return f'{self.year_month}: {self.ops:,} ops'


class SentNotification(models.Model):
    """
    Idempotency ledger for one-shot notification emails.

    Both schedulers (in-app APScheduler + the external daily cron) can fire more
    than once a day. Before sending a reminder we record a unique dedup_key here;
    if the key already exists we skip, so the same email is never sent twice —
    no matter how often the cron runs. The key embeds the target date, so a
    genuinely new reminder (e.g. after a file's expiry is extended, or a new
    billing period) still goes out.
    """
    dedup_key  = models.CharField(max_length=180, unique=True, db_index=True)
    user       = models.ForeignKey(
        'users.User', null=True, blank=True,
        on_delete=models.CASCADE, related_name='+',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'sent_notifications'
        indexes  = [models.Index(fields=['created_at'])]

    def __str__(self):
        return self.dedup_key
