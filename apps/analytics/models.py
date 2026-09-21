import uuid
from django.db import models


class FileEvent(models.Model):
    """
    Immutable event record for every view/download/share on a file.
    Written once, never updated. High-volume table — keep it lean.
    """

    class EventType(models.TextChoices):
        VIEW        = 'view',        'View'
        DOWNLOAD    = 'download',    'Download'
        SHARE_CLICK = 'share_click', 'Share Click'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    file        = models.ForeignKey(
        'files.File',
        on_delete=models.CASCADE,
        related_name='events',
    )
    fingerprint = models.ForeignKey(
        'core.DeviceFingerprint',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='events',
    )

    event_type   = models.CharField(max_length=16, choices=EventType.choices, db_index=True)

    # Request metadata (snapshot at event time — never updated)
    ip_address   = models.GenericIPAddressField(blank=True, null=True)
    country_code = models.CharField(max_length=2, blank=True, null=True)
    city         = models.CharField(max_length=128, blank=True, null=True)
    device_type  = models.CharField(max_length=16, blank=True, null=True)
    browser      = models.CharField(max_length=64, blank=True, null=True)
    os           = models.CharField(max_length=64, blank=True, null=True)
    referrer     = models.CharField(max_length=2048, blank=True, null=True)
    is_bot       = models.BooleanField(default=False)

    # IP intelligence (ip-api.com) — ported from Linksterr's gateway
    isp             = models.CharField(max_length=128, blank=True, null=True)
    is_proxy        = models.BooleanField(default=False, db_index=True)
    is_vpn          = models.BooleanField(default=False, db_index=True)
    is_hosting      = models.BooleanField(default=False)
    # residential | mobile | datacenter | proxy | vpn | unknown
    connection_type = models.CharField(max_length=16, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'file_events'
        indexes  = [
            models.Index(fields=['file', 'event_type', 'created_at']),
            models.Index(fields=['fingerprint', 'created_at']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return f'{self.event_type} on {self.file_id} at {self.created_at}'
