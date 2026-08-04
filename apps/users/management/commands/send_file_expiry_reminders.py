"""
Send a heads-up email ~1 day before a user's files are auto-deleted.

Free-plan files carry an expires_at (retention window). This emails the owner
once, the day before deletion, listing the expiring files and nudging an
upgrade (Premium = files kept forever). Premium+ files have no expires_at, so
they're never matched.

Run daily (chained in the daily_maintenance cron task):
    python manage.py send_file_expiry_reminders
"""
from datetime import datetime, timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.utils import timezone

MAX_FILES_SHOWN = 8   # list at most this many file names in the email


def _fmt_size(size: int) -> str:
    size = size or 0
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024:
            return f'{size:.1f} {unit}'
        size /= 1024
    return f'{size:.1f} PB'


class Command(BaseCommand):
    help = 'Email users ~24h before their Free-plan files are auto-deleted.'

    def handle(self, *args, **options):
        from apps.files.models import File

        now        = timezone.now()
        window_end = now + timedelta(hours=24)

        # Owned files expiring in the next 24h. expires_at is only set for plans
        # with retention (Free); Premium+ are forever (expires_at NULL) → excluded.
        files = (
            File.objects.filter(
                is_anonymous=False,
                owner__isnull=False,
                status__in=(File.Status.READY, File.Status.CLAIMED),
                expires_at__gt=now,
                expires_at__lte=window_end,
            )
            # Grace-held (formerly-premium) files get their own reactivation
            # emails via send_winback_emails — don't send the generic reminder too.
            .exclude(grace_hold=True)
            .select_related('owner')
            .order_by('expires_at')
        )

        # Group by owner
        by_owner = {}
        for f in files:
            if not (f.owner and f.owner.email):
                continue
            by_owner.setdefault(f.owner, []).append(f)

        from apps.core.notifications import was_sent, mark_sent

        sent = errors = skipped = 0
        for owner, owner_files in by_owner.items():
            # Dedup: at most one reminder per owner per deletion-date, no matter
            # how many times the scheduler fires. Keyed on the soonest expiry so
            # a genuinely new batch (different date) still triggers a reminder.
            soonest = min(f.expires_at for f in owner_files)
            key = f'file_expiry_24h:{owner.pk}:{soonest:%Y-%m-%d}'
            if was_sent(key):
                skipped += 1
                continue
            try:
                self._send(owner, owner_files)
                mark_sent(key, owner)
                sent += 1
                self.stdout.write(f'  Reminder → {owner.email} ({len(owner_files)} file[s])')
            except Exception as e:
                errors += 1
                self.stderr.write(f'  ERROR {owner.email}: {e}')

        self.stdout.write(f'  (skipped {skipped} already-reminded)')

        self.stdout.write(self.style.SUCCESS(f'Done. Sent: {sent}, Errors: {errors}'))

    def _send(self, owner, owner_files):
        frontend    = settings.FRONTEND_URL
        soonest     = min(f.expires_at for f in owner_files)
        retention   = settings.PLAN_CONFIG.get('free', {}).get('retention_days', 7)
        shown       = owner_files[:MAX_FILES_SHOWN]
        more_count  = max(0, len(owner_files) - MAX_FILES_SHOWN)

        html = render_to_string('emails/file_expiry.html', {
            'file_count':     len(owner_files),
            'files':          [{'name': f.original_name, 'size': _fmt_size(f.size)} for f in shown],
            'more_count':     more_count,
            'retention_days': retention,
            'expires_str':    soonest.strftime('%b %d, %Y %H:%M UTC'),
            'upgrade_url':    f'{frontend}/pricing',
            'dashboard_url':  f'{frontend}/dashboard',
            'frontend_url':   frontend,
            'year':           datetime.now().year,
        })

        subject = (
            'Your Filesterr file will be deleted in 24 hours'
            if len(owner_files) == 1 else
            f'{len(owner_files)} of your Filesterr files will be deleted in 24 hours'
        )
        send_mail(
            subject=subject,
            message=(
                f'Heads up — {len(owner_files)} file(s) on your Free plan will be '
                f'deleted around {soonest:%b %d, %Y %H:%M UTC}. '
                f'Upgrade to Premium to keep them forever: {frontend}/pricing'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[owner.email],
            html_message=html,
            fail_silently=False,
        )
