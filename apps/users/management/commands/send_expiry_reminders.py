"""
Management command: send subscription expiry reminder emails.

Sadece kripto ile ödeme yapan kullanıcılara gönderilir.
3 gün kala ve 1 gün kala birer email gönderilir.

Kullanım (cron ile günlük çalıştır):
    python manage.py send_expiry_reminders

Railway / Render cron job örneği:
    0 9 * * *  cd /app && python manage.py send_expiry_reminders
"""
from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.contrib.auth import get_user_model

User = get_user_model()

REMINDER_DAYS = [3, 1]   # days before expiry to send reminder


class Command(BaseCommand):
    help = 'Send subscription expiry reminder emails to crypto-paying users.'

    def handle(self, *args, **options):
        from apps.core.notifications import was_sent, mark_sent

        now  = datetime.now(tz=timezone.utc)
        sent = 0
        errors = 0

        for days in REMINDER_DAYS:
            window_start = now + timedelta(days=days) - timedelta(hours=1)
            window_end   = now + timedelta(days=days) + timedelta(hours=1)

            users = User.objects.filter(
                payment_method=User.PaymentMethod.CRYPTO,
                plan_expires_at__range=(window_start, window_end),
            ).exclude(plan__in=('free', 'anonymous'))

            for user in users:
                # Dedup: one reminder per user per milestone per expiry-date, so
                # a scheduler that fires several times inside the ±1h window (or
                # both APScheduler + the daily cron) can't double-send.
                key = f'sub_expiry_{days}d:{user.pk}:{user.plan_expires_at:%Y-%m-%d}'
                if was_sent(key):
                    continue
                try:
                    self._send_reminder(user, days)
                    mark_sent(key, user)
                    sent += 1
                    self.stdout.write(f'  Sent {days}d reminder → {user.email}')
                except Exception as e:
                    errors += 1
                    self.stderr.write(f'  ERROR {user.email}: {e}')

        self.stdout.write(self.style.SUCCESS(
            f'Done. Sent: {sent}, Errors: {errors}'
        ))

    def _send_reminder(self, user, days_left: int):
        plan_names = {
            'premium': 'Premium',
            'pro':     'Pro',
            'promax':  'Pro Max',
        }
        plan_name  = plan_names.get(user.plan, user.plan.title())
        expires_at = user.plan_expires_at.strftime('%B %d, %Y')
        renew_url  = f'{settings.FRONTEND_URL}/pricing'

        html = render_to_string('emails/subscription_expiry.html', {
            'plan_name':    plan_name,
            'days_left':    days_left,
            'expires_at':   expires_at,
            'renew_url':    renew_url,
            'frontend_url': settings.FRONTEND_URL,
            'year':         datetime.now().year,
        })

        send_mail(
            subject=f'Your Filesterr {plan_name} plan expires in {days_left} day{"s" if days_left > 1 else ""}',
            message=(
                f'Your {plan_name} plan expires on {expires_at}.\n'
                f'Renew at: {renew_url}'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            html_message=html,
            fail_silently=False,
        )
