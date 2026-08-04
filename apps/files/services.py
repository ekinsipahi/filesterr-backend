"""
File storage services:
  - delete_file_from_backend()  — deletes from R2 (or legacy MediaFire for old records)
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.db.models import F, Sum
from django.utils import timezone

logger = logging.getLogger(__name__)


def claim_anon_files(user, visitor_id: str = '', fp_hash: str = '') -> int:
    """
    Transfer anonymous files to user. Looks up by visitor_id (cookie) AND
    fp_hash (header fingerprint) — whichever finds records first wins.
    Called automatically on registration and OAuth sign-up.
    Returns number of files claimed. Never raises.
    """
    if not visitor_id and not fp_hash:
        return 0
    try:
        from apps.core.models import DeviceFingerprint
        from apps.files.models import File

        fps = DeviceFingerprint.objects.none()
        if visitor_id:
            fps = DeviceFingerprint.objects.filter(visitor_id=visitor_id)
        if not fps.exists() and fp_hash:
            fps = DeviceFingerprint.objects.filter(fp_hash=fp_hash)
        if not fps.exists():
            logger.debug(
                'claim_anon_files: no fingerprint found for user %s (visitor_id=%s fp_hash=%s)',
                user.pk, visitor_id, fp_hash,
            )
            return 0

        plan_cfg  = settings.PLAN_CONFIG.get(user.plan, settings.PLAN_CONFIG['free'])
        limit     = plan_cfg['storage_limit']
        used      = File.objects.filter(
            owner=user,
            status__in=('ready', 'claimed'),
        ).aggregate(total=Sum('size'))['total'] or 0

        anon_size = File.objects.filter(
            fingerprint__in=fps,
            owner__isnull=True,
            status='ready',
        ).aggregate(total=Sum('size'))['total'] or 0

        if used + anon_size > limit:
            logger.warning(
                'claim_anon_files: user %s storage limit would be exceeded — skipping claim',
                user.pk,
            )
            return 0

        now = timezone.now()
        # New retention starts from claim time based on the owner's plan
        # (forever for premium+, otherwise plan retention_days). Fixes files
        # keeping the 24 h anonymous expiry after being claimed.
        retention_days = plan_cfg.get('retention_days')
        new_expires    = now + timedelta(days=retention_days) if retention_days else None

        claimed = File.objects.filter(
            fingerprint__in=fps,
            owner__isnull=True,
            status='ready',
        ).update(
            owner=user, status='claimed', claimed_at=now,
            is_anonymous=False, expires_at=new_expires,
        )

        fps.filter(user__isnull=True).update(user=user)

        logger.info('claim_anon_files: %d file(s) claimed for user %s', claimed, user.pk)
        return claimed
    except Exception:
        logger.exception('claim_anon_files failed for user %s', user.pk)
        return 0


def apply_downgrade_grace(user) -> int:
    """
    A paid plan just lapsed → the user is now 'free'. Instead of deleting their
    previously-"forever" files on the next cleanup run, stamp them with a grace
    deadline (settings.PLAN_GRACE_DAYS) and flag them, so we can send
    reactivation emails and restore them if the user re-subscribes in time.
    Only touches files that had no deadline (the forever ones). Never raises.
    """
    try:
        from apps.files.models import File
        days     = getattr(settings, 'PLAN_GRACE_DAYS', 30)
        deadline = timezone.now() + timedelta(days=days)
        n = File.objects.filter(
            owner=user,
            is_anonymous=False,
            expires_at__isnull=True,
            grace_hold=False,
            status__in=(File.Status.READY, File.Status.CLAIMED, File.Status.UPLOADING),
        ).update(expires_at=deadline, grace_hold=True)
        if n:
            logger.info('apply_downgrade_grace: %d file(s) → %dd grace for user %s', n, days, user.pk)
        return n
    except Exception:
        logger.exception('apply_downgrade_grace failed for user %s', getattr(user, 'pk', '?'))
        return 0


def revert_downgrade_grace(user) -> int:
    """
    User re-subscribed to a forever plan during the grace window → restore their
    grace-held files back to 'forever' (clear the deadline + flag). Never raises.
    """
    try:
        from apps.files.models import File
        n = File.objects.filter(owner=user, grace_hold=True).update(
            expires_at=None, grace_hold=False,
        )
        if n:
            logger.info('revert_downgrade_grace: %d file(s) → forever for user %s', n, user.pk)
        return n
    except Exception:
        logger.exception('revert_downgrade_grace failed for user %s', getattr(user, 'pk', '?'))
        return 0


def delete_file_from_backend(file_obj) -> bool:
    """
    Delete the physical file from R2 (or legacy MediaFire for old records).
    Never raises — returns True if the object was deleted from storage, False on error.

    NOTE: we do NOT guard the R2 delete with exists() — on Cloudflare R2 head_object
    can return 404/False for objects that are actually present, which silently skipped
    the delete and orphaned files in the bucket. delete() is idempotent on S3/R2, so we
    call it unconditionally.
    """
    try:
        if file_obj.storage_backend == 'mediafire':
            # Legacy files uploaded before the MediaFire → R2 migration.
            if file_obj.mediafire_quickkey and file_obj.mediafire_account_id:
                from apps.core.storage.mediafire import delete_file as mf_delete
                from apps.core.models import MediaFireAccount
                mf_delete(file_obj.mediafire_account, file_obj.mediafire_quickkey)
                MediaFireAccount.objects.filter(pk=file_obj.mediafire_account_id).update(
                    used_bytes=F('used_bytes') - max(0, file_obj.size)
                )
            return True
        else:
            if file_obj.storage_key:
                default_storage.delete(file_obj.storage_key)
                logger.info('Deleted from R2: %s (file=%s)', file_obj.storage_key, file_obj.pk)
            return True
    except Exception:
        logger.exception('delete_file_from_backend failed for file %s (backend=%s)',
                         file_obj.pk, file_obj.storage_backend)
        return False
