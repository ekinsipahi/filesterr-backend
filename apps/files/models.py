import uuid
from django.db import models
from django.utils import timezone
from apps.core.models import UUIDModel, TimeStampedModel


class Folder(UUIDModel, TimeStampedModel):
    """
    Virtual folder to organise files. Available to premium+ users.
    Supports one level of nesting (parent → children).
    """
    name   = models.CharField(max_length=255)
    owner  = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='folders',
    )
    parent = models.ForeignKey(
        'self',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='children',
    )

    class Meta:
        db_table        = 'folders'
        unique_together = [('name', 'owner', 'parent')]

    def __str__(self):
        return self.name


class File(UUIDModel, TimeStampedModel):
    """
    Every uploaded file — anonymous or owned.
    Files are never read/executed; we only store & serve them as-is.
    """

    class Status(models.TextChoices):
        UPLOADING  = 'uploading',  'Uploading'
        READY      = 'ready',      'Ready'
        CLAIMED    = 'claimed',    'Claimed'     # anon → owned
        DELETED    = 'deleted',    'Deleted'
        QUARANTINE = 'quarantine', 'Quarantine'

    # Ownership — either owner or fingerprint, never both null in practice
    owner       = models.ForeignKey(
        'users.User',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='files',
    )
    fingerprint = models.ForeignKey(
        'core.DeviceFingerprint',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='files',
    )
    # Gate device cookie (fstr_did) of the browser that uploaded the file: its own views of the
    # download gate are reported to Linksterr without an owner, so an uploader never pays themself.
    uploader_device = models.CharField(max_length=32, blank=True, default='')
    # Owner 2026-12-09: every download page shows the sponsor step (that is what pays the owner). A paid-plan
    # owner may switch it off for one file; that file then earns nothing. Ignored while the owner is not paid.
    gate_off = models.BooleanField(default=False)

    # Organisation (premium+ only)
    folder = models.ForeignKey(
        Folder,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='files_in_folder',
    )

    class StorageBackend(models.TextChoices):
        R2        = 'r2',        'Cloudflare R2'
        MEDIAFIRE = 'mediafire', 'MediaFire'

    # File metadata (never trust client mime — set by server on finalize)
    original_name = models.CharField(max_length=512)
    # Nullable: R2 files have a path here; MediaFire files use mediafire_quickkey instead
    storage_key   = models.CharField(max_length=1024, unique=True, blank=True, null=True)
    mime_type     = models.CharField(max_length=128, blank=True, null=True)
    size          = models.PositiveBigIntegerField(default=0)  # bytes

    # Storage backend routing
    storage_backend    = models.CharField(
        max_length=16,
        choices=StorageBackend.choices,
        default=StorageBackend.R2,
        db_index=True,
    )
    mediafire_quickkey = models.CharField(max_length=64, blank=True, null=True)
    mediafire_account  = models.ForeignKey(
        'core.MediaFireAccount',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='files',
    )

    # Lifecycle
    status      = models.CharField(max_length=12, choices=Status.choices, default=Status.UPLOADING, db_index=True)
    is_anonymous = models.BooleanField(default=False, db_index=True)
    claimed_at  = models.DateTimeField(null=True, blank=True)

    # Public sharing
    share_token    = models.UUIDField(unique=True, default=uuid.uuid4, db_index=True)
    download_count = models.PositiveBigIntegerField(default=0)
    expires_at     = models.DateTimeField(null=True, blank=True)
    # True when a formerly "forever" (paid) file was given a grace deadline
    # after the owner's plan lapsed. Lets us (a) send premium-reactivation
    # emails instead of the generic reminder and (b) restore it to forever
    # if the owner re-subscribes during the grace window.
    grace_hold     = models.BooleanField(default=False, db_index=True)

    # Premium link options
    is_one_time           = models.BooleanField(default=False)
    is_password_protected = models.BooleanField(default=False)
    password_hash         = models.CharField(max_length=256, blank=True, null=True)

    class Meta:
        db_table = 'files'
        indexes  = [
            models.Index(fields=['owner', 'status']),
            models.Index(fields=['fingerprint', 'status']),
            models.Index(fields=['share_token']),
            models.Index(fields=['expires_at']),
            models.Index(fields=['folder', 'owner']),
            # Admin changelist orders by -created_at; without this the DB sorts
            # the whole table on every load (a major changelist-timeout cause).
            models.Index(fields=['-created_at'], name='files_created_desc_idx'),
        ]

    def __str__(self):
        return f'{self.original_name} ({self.size_display})'

    @property
    def size_display(self) -> str:
        size = self.size
        for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
            if size < 1024:
                return f'{size:.1f} {unit}'
            size /= 1024
        return f'{size:.1f} PB'

    @property
    def is_expired(self) -> bool:
        return bool(self.expires_at and timezone.now() > self.expires_at)
