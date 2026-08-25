"""
Revoke premium from users whose subscription has lapsed.

Runs daily (chained in daily_maintenance, BEFORE send_winback_emails). Handles
every paid user whose plan_expires_at has passed — not just crypto:

  • Crypto (one-time payment, no renewal): downgrade to free + start grace.
  • Paddle/card: DON'T trust the webhook (it can be missed — e.g. while the
    backend URL changes). Ask Paddle for the real subscription status and
    reconcile — active payers get their expiry date healed, genuinely ended
    ones get revoked. See paddle.reconcile_lapsed_subscription.

The lazy per-request downgrade in ExpiryAwareJWTAuthentication only fires when a
user makes a request, so without this a lapsed user who never returns (or whose
Paddle webhook was missed) would keep premium forever.

    python manage.py expire_lapsed_plans
"""
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = 'Revoke premium from lapsed subscriptions (crypto + Paddle) daily.'

    def handle(self, *args, **options):
        from apps.users.models import User
        from apps.files.services import apply_downgrade_grace
        from apps.payments.paddle import reconcile_lapsed_subscription

        now = timezone.now()
        lapsed = User.objects.filter(
            plan__in=('premium', 'pro', 'promax'),
            plan_expires_at__isnull=False,
            plan_expires_at__lte=now,
        )

        crypto_downgraded = paddle_downgraded = paddle_active = skipped = errors = 0
        for user in lapsed.iterator():
            try:
                if user.payment_method == User.PaymentMethod.CRYPTO:
                    user.plan            = 'free'
                    user.plan_expires_at = None
                    user.save(update_fields=['plan', 'plan_expires_at', 'updated_at'])
                    apply_downgrade_grace(user)
                    crypto_downgraded += 1
                    self.stdout.write(f'  [crypto] revoked {user.pk} ({user.email})')
                else:
                    # Paddle / card — verify against Paddle before revoking.
                    outcome = reconcile_lapsed_subscription(user)
                    if outcome == 'downgraded':
                        paddle_downgraded += 1
                        self.stdout.write(f'  [paddle] revoked {user.pk} ({user.email})')
                    elif outcome == 'active':
                        paddle_active += 1
                        self.stdout.write(f'  [paddle] still active, expiry healed {user.pk} ({user.email})')
                    else:
                        skipped += 1
                        self.stdout.write(f'  [paddle] skipped (transient) {user.pk} ({user.email})')
            except Exception as e:
                errors += 1
                self.stderr.write(f'  ERROR user {user.pk}: {e}')

        self.stdout.write(self.style.SUCCESS(
            f'Done. crypto_revoked={crypto_downgraded} paddle_revoked={paddle_downgraded} '
            f'paddle_active={paddle_active} skipped={skipped} errors={errors}'
        ))
