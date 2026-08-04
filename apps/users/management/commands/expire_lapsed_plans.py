"""
Proactively downgrade CRYPTO plans whose subscription has lapsed.

Crypto is a one-time payment — there is no renewal webhook. The lazy per-request
downgrade in ExpiryAwareJWTAuthentication only fires when the user makes a
request, so a crypto user who never returns would never be downgraded, never
enter the grace window, and never get the win-back emails.

This command runs daily and downgrades any crypto user whose plan_expires_at has
passed, starting their grace window (apply_downgrade_grace) — which is what
drives send_winback_emails. Paddle users are handled by webhooks
(subscription.canceled / past_due) + the lazy auth path, so they're excluded.

Run daily (chained in daily_maintenance, BEFORE send_winback_emails):
    python manage.py expire_lapsed_plans
"""
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = 'Downgrade lapsed crypto subscriptions and start their grace window.'

    def handle(self, *args, **options):
        from apps.users.models import User
        from apps.files.services import apply_downgrade_grace

        now = timezone.now()
        users = User.objects.filter(
            plan__in=('premium', 'pro', 'promax'),
            payment_method=User.PaymentMethod.CRYPTO,
            plan_expires_at__isnull=False,
            plan_expires_at__lte=now,
        )

        downgraded = errors = 0
        for user in users.iterator():
            try:
                user.plan            = 'free'
                user.plan_expires_at = None
                user.save(update_fields=['plan', 'plan_expires_at', 'updated_at'])
                apply_downgrade_grace(user)
                downgraded += 1
                self.stdout.write(f'  downgraded crypto user {user.pk} ({user.email})')
            except Exception as e:
                errors += 1
                self.stderr.write(f'  ERROR user {user.pk}: {e}')

        self.stdout.write(self.style.SUCCESS(
            f'Done. Downgraded {downgraded} lapsed crypto plan(s), {errors} error(s).'
        ))
