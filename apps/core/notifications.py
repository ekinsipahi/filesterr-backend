"""
Dedup helpers for one-shot notification emails.

Reminder commands call was_sent(key) before sending and mark_sent(key) after a
successful send. The key uniquely identifies the notification (including its
target date), so no matter how often the scheduler fires, each reminder goes out
at most once. See apps.core.models.SentNotification.
"""
import logging

logger = logging.getLogger(__name__)


def was_sent(dedup_key: str) -> bool:
    """True if this notification has already been recorded as sent."""
    try:
        from apps.core.models import SentNotification
        return SentNotification.objects.filter(dedup_key=dedup_key).exists()
    except Exception:
        # On any DB error, report "not sent" would risk a resend; report "sent"
        # to stay safe against spam. A missed reminder beats a mail storm.
        logger.exception('was_sent check failed for %s — treating as sent', dedup_key)
        return True


def mark_sent(dedup_key: str, user=None) -> None:
    """Record that a notification was sent. Idempotent (get_or_create)."""
    try:
        from apps.core.models import SentNotification
        SentNotification.objects.get_or_create(dedup_key=dedup_key, defaults={'user': user})
    except Exception:
        logger.exception('mark_sent failed for %s', dedup_key)
