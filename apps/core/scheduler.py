"""
In-process background scheduler — no Celery, no Redis required.
Uses APScheduler's BackgroundScheduler which runs in a daemon thread
inside the Django/Gunicorn process.

Celery/Celery Beat can replace this later; simply remove the start() call
in apps.py and set up Celery Beat tasks instead.

Caveat: if Gunicorn runs with multiple workers (--workers > 1), each worker
runs its own scheduler. For a startup on a single Gunicorn instance this is
fine. To prevent duplicate runs with multiple workers, set --workers=1 or
use Gunicorn's --preload flag with a lock guard below.
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def _run_cleanup():
    """Wrapper so APScheduler can call the management command cleanly."""
    try:
        from django.core.management import call_command
        call_command('cleanup_expired_files')
    except Exception as e:
        logger.error('Scheduled cleanup_expired_files failed: %s', e)


def _run_expiry_reminders():
    try:
        from django.core.management import call_command
        call_command('send_expiry_reminders')
    except Exception as e:
        logger.error('Scheduled send_expiry_reminders failed: %s', e)


def start():
    """
    Start the background scheduler. Safe to call multiple times — won't
    start a second scheduler if one is already running.
    """
    global _scheduler

    if _scheduler is not None and _scheduler.running:
        return

    _scheduler = BackgroundScheduler(timezone='UTC')

    # Daily at 03:00 UTC — delete anonymous (24 h) and free (7 d) expired files
    _scheduler.add_job(
        _run_cleanup,
        CronTrigger(hour=3, minute=0),
        id='cleanup_expired_files',
        replace_existing=True,
    )

    # Daily at 08:00 UTC — email users whose files expire soon
    _scheduler.add_job(
        _run_expiry_reminders,
        CronTrigger(hour=8, minute=0),
        id='send_expiry_reminders',
        replace_existing=True,
    )

    _scheduler.start()
    logger.info('Background scheduler started (cleanup=03:00 UTC, reminders=08:00 UTC)')


def stop():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
