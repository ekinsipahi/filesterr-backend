"""
Grant a user unlimited, never-expiring premium.

Setting plan_expires_at=None means neither the lazy downgrade in
ExpiryAwareJWTAuthentication (it only acts when plan_expires_at is set) nor the
daily expire_lapsed_plans cron (it filters plan_expires_at__isnull=False) will
ever touch the account — so the plan is genuinely permanent.

    python manage.py grant_premium ekin@example.com                 # promax (default)
    python manage.py grant_premium ekin@example.com --plan premium  # a specific tier
"""
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Grant a user unlimited (never-expiring) premium/pro/promax.'

    def add_arguments(self, parser):
        parser.add_argument('email')
        parser.add_argument(
            '--plan', default='promax',
            choices=['premium', 'pro', 'promax'],
            help='Plan tier to grant (default: promax).',
        )

    def handle(self, *args, **options):
        from apps.users.models import User

        email = options['email'].strip()
        plan  = options['plan']

        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            raise CommandError(f'No user found with email {email!r}')

        user.plan            = plan
        user.plan_expires_at = None   # forever — never revoked by cron or auth
        user.save(update_fields=['plan', 'plan_expires_at'])

        # Make ALL their existing files forever too: clear any expiry (e.g. a
        # free-era 7-day window) and grace hold, so nothing is ever deleted and
        # no bogus "deleted soon" reminder fires.
        from apps.files.models import File
        n = File.objects.filter(
            owner=user,
            status__in=('ready', 'claimed', 'uploading'),
        ).update(expires_at=None, grace_hold=False)

        self.stdout.write(self.style.SUCCESS(
            f'✓ {user.email} → {plan.upper()}, unlimited (no expiry, never revoked). '
            f'{n} file(s) set to never expire.'
        ))
