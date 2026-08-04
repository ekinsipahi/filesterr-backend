"""
Win-back emails for users whose paid plan lapsed and whose formerly-"forever"
files are now inside a grace window (File.grace_hold=True, expires_at set).

Two milestones, both driven off the file's grace deadline (expires_at):

  • Soft-sell  — settings.WINBACK_SOFTSELL_DAY days after downgrade
                 (i.e. GRACE - WINBACK_SOFTSELL_DAY days before deletion).
                 Gentle "come back to Premium, keep your files forever" nudge.
  • Final      — the day before deletion ("your files are deleted tomorrow").
                 Urgent last-chance reactivation.

Grace-held files are excluded from the generic send_file_expiry_reminders so
users get these premium-focused emails instead of the standard one.

Run daily (chained in daily_maintenance):
    python manage.py send_winback_emails
"""
from datetime import datetime, timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.utils import timezone

MAX_FILES_SHOWN = 8


def _fmt_size(size: int) -> str:
    size = size or 0
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024:
            return f'{size:.1f} {unit}'
        size /= 1024
    return f'{size:.1f} PB'


class Command(BaseCommand):
    help = 'Email former-paid users during their file grace window to win them back.'

    def handle(self, *args, **options):
        from apps.files.models import File
        from apps.core.notifications import was_sent, mark_sent

        now   = timezone.now()
        grace = getattr(settings, 'PLAN_GRACE_DAYS', 30)
        soft  = getattr(settings, 'WINBACK_SOFTSELL_DAY', 14)

        # Soft-sell fires `soft` days after downgrade = (grace - soft) days before
        # deletion. Final fires the day before deletion.
        soft_date  = (now + timedelta(days=max(1, grace - soft))).date()
        final_date = (now + timedelta(days=1)).date()

        milestones = [
            ('softsell', soft_date,  'emails/winback_softsell.html', self._soft_subject),
            ('final',    final_date, 'emails/winback_final.html',    self._final_subject),
        ]

        sent = errors = 0
        for kind, target_date, template, subject_fn in milestones:
            files = (
                File.objects.filter(
                    grace_hold=True,
                    owner__isnull=False,
                    status__in=(File.Status.READY, File.Status.CLAIMED),
                    expires_at__date=target_date,
                )
                .select_related('owner')
                .order_by('expires_at')
            )

            by_owner = {}
            for f in files:
                if f.owner and f.owner.email:
                    by_owner.setdefault(f.owner, []).append(f)

            for owner, owner_files in by_owner.items():
                # Dedup: one email per owner per milestone per deletion-date.
                soonest = min(f.expires_at for f in owner_files)
                key = f'winback_{kind}:{owner.pk}:{soonest:%Y-%m-%d}'
                if was_sent(key):
                    continue
                try:
                    self._send(owner, owner_files, template, subject_fn, now)
                    mark_sent(key, owner)
                    sent += 1
                    self.stdout.write(f'  [{kind}] → {owner.email} ({len(owner_files)} file[s])')
                except Exception as e:
                    errors += 1
                    self.stderr.write(f'  [{kind}] ERROR {owner.email}: {e}')

        self.stdout.write(self.style.SUCCESS(f'Done. Sent: {sent}, Errors: {errors}'))

    # ── email builders ──────────────────────────────────────────────────────
    def _soft_subject(self, days_left, count):
        return f'Your Filesterr files are still here — {days_left} days left 💚'

    def _final_subject(self, days_left, count):
        return '⏰ Last chance — your Filesterr files are deleted tomorrow'

    def _send(self, owner, owner_files, template, subject_fn, now):
        frontend   = settings.FRONTEND_URL
        soonest    = min(f.expires_at for f in owner_files)
        days_left  = max(1, round((soonest - now).total_seconds() / 86400))
        shown      = owner_files[:MAX_FILES_SHOWN]
        more_count = max(0, len(owner_files) - MAX_FILES_SHOWN)

        html = render_to_string(template, {
            'file_count':    len(owner_files),
            'files':         [{'name': f.original_name, 'size': _fmt_size(f.size)} for f in shown],
            'more_count':    more_count,
            'days_left':     days_left,
            'expires_str':   soonest.strftime('%b %d, %Y %H:%M UTC'),
            'reactivate_url': f'{frontend}/pricing',
            'dashboard_url': f'{frontend}/dashboard',
            'frontend_url':  frontend,
            'year':          datetime.now().year,
        })

        send_mail(
            subject=subject_fn(days_left, len(owner_files)),
            message=(
                f'{len(owner_files)} file(s) you uploaded on Filesterr will be permanently '
                f'deleted around {soonest:%b %d, %Y %H:%M UTC} ({days_left} day(s) left). '
                f'Reactivate Premium to keep them forever: {frontend}/pricing'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[owner.email],
            html_message=html,
            fail_silently=False,
        )
