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


def _run_daily_maintenance():
    """
    Run the FULL daily maintenance chain in-process — same steps the external
    cron's `daily_maintenance` task runs, in the same order. Each step is
    isolated so one failure doesn't block the rest.

    This makes the whole chain (expire lapsed plans → reminders → win-back →
    cleanup → purge → subscription reminders) run reliably even if the external
    cron is misconfigured. Every reminder is de-duplicated via SentNotification,
    so if the external cron ALSO fires, no email is ever sent twice.
    """
    from apps.core.cron import DAILY_CHAIN, _run_single
    for step in DAILY_CHAIN:
        try:
            _run_single(step)
        except Exception as e:
            logger.error('Scheduled daily_maintenance step %s failed: %s', step, e)


def _run_linksterr_mirror():
    try:
        from apps.promoted import linksterr
        linksterr.run_mirror()
    except Exception as e:
        logger.error('linksterr campaign mirror failed: %s', e)


def _run_linksterr_push():
    try:
        from apps.promoted import linksterr
        linksterr.run_push()
    except Exception as e:
        logger.error('linksterr event push failed: %s', e)


def _run_linksterr_earnings():
    try:
        from apps.promoted import linksterr
        linksterr.run_earnings()
    except Exception as e:
        logger.error('linksterr earnings pull failed: %s', e)


def start():
    """
    Start the background scheduler. Safe to call multiple times — won't
    start a second scheduler if one is already running.
    """
    global _scheduler

    if _scheduler is not None and _scheduler.running:
        return

    _scheduler = BackgroundScheduler(timezone='UTC')

    # Once daily at 03:00 UTC — run the entire maintenance chain in-process.
    # De-dup (SentNotification) makes this safe even if the external cron fires
    # the same chain too, so there's only ever ONE job here.
    _scheduler.add_job(
        _run_daily_maintenance,
        CronTrigger(hour=3, minute=0),
        id='daily_maintenance',
        replace_existing=True,
    )

    # Promoted gate ⇄ Linksterr: mirror campaigns every 15 min, push gate events and pull earnings hourly.
    # Both are idempotent and take a cache lock, so several workers can't double-run them.
    _scheduler.add_job(_run_linksterr_mirror, CronTrigger(minute='*/15'), id='linksterr_mirror',
                       replace_existing=True)
    _scheduler.add_job(_run_linksterr_push, CronTrigger(minute=7), id='linksterr_push',
                       replace_existing=True)
    # Uploader earnings computed by Linksterr (shadow until it says live): hourly, after the push.
    _scheduler.add_job(_run_linksterr_earnings, CronTrigger(minute=37), id='linksterr_earnings',
                       replace_existing=True)

    _scheduler.start()
    logger.info('Background scheduler started (daily_maintenance=03:00 UTC, linksterr sync)')


def stop():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
