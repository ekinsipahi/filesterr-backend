"""
Find accounts that hold a paid plan without having paid for it, and (only when
explicitly told) revoke them.

Background (2026-12-09): `plan` was client-writable on POST /auth/register/ and
PATCH /auth/me/, so anyone could self-grant premium/pro/promax with no expiry.
That hole is closed in apps/users/api/serializers.py; this command cleans up.

A paid plan is "unbacked" when the user is not staff and has no Payment in
confirmed/finished status for any paid tier. Owner grants made with
`grant_premium` have no Payment either, so they ALSO show up here: review the
list before revoking anything.

    python manage.py audit_paid_plans                       # list only (read-only)
    python manage.py audit_paid_plans --search i186         # filter by email/username
    python manage.py audit_paid_plans --revoke a@b.com      # dry run: shows what would change
    python manage.py audit_paid_plans --revoke a@b.com --yes   # actually downgrade to free
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q, Sum

PAID = ('premium', 'pro', 'promax')


class Command(BaseCommand):
    help = 'List (and optionally revoke) paid plans that are not backed by a payment.'

    def add_arguments(self, parser):
        parser.add_argument('--search', default='', help='Only users whose email/username contains this text.')
        parser.add_argument('--revoke', action='append', default=[], metavar='EMAIL',
                            help='Downgrade this account to free (repeatable). Needs --yes to write.')
        parser.add_argument('--yes', action='store_true', help='Really write the --revoke changes.')

    def handle(self, *args, **opts):
        from apps.files.models import File
        from apps.payments.models import Payment
        from apps.users.models import User

        if opts['revoke']:
            return self._revoke(opts['revoke'], opts['yes'])

        paid_users = User.objects.filter(plan__in=PAID, is_staff=False, is_superuser=False)
        if opts['search']:
            s = opts['search']
            paid_users = paid_users.filter(Q(email__icontains=s) | Q(username__icontains=s))

        backed = set(Payment.objects.filter(status__in=('confirmed', 'finished'), plan__in=PAID)
                     .values_list('user_id', flat=True))
        rows = [u for u in paid_users.order_by('-created_at') if u.pk not in backed]

        self.stdout.write(f'Paid-plan accounts (non-staff): {paid_users.count()}  ·  '
                          f'NOT backed by a confirmed/finished payment: {len(rows)}\n')
        for u in rows:
            files = File.objects.filter(owner=u).exclude(status='deleted')
            agg = files.aggregate(total=Sum('size'))
            size_gb = (agg['total'] or 0) / 1024 ** 3
            any_payment = Payment.objects.filter(user=u).values_list('status', flat=True)
            self.stdout.write(
                f'{u.email:<40} user={u.username or "-":<20} plan={u.plan:<7} '
                f'expires={u.plan_expires_at or "NEVER"!s:<25} joined={u.created_at:%Y-%m-%d %H:%M} '
                f'updated={u.updated_at:%Y-%m-%d %H:%M} provider={u.provider} verified={u.is_email_verified} '
                f'api_key={"yes" if u.api_key else "no"} files={files.count()} size={size_gb:.2f}GB '
                f'payments={list(any_payment) or "none"}'
            )
        if rows:
            self.stdout.write('\nReview the list: owner grants (grant_premium) also appear here. '
                              'Revoke with --revoke EMAIL [--revoke EMAIL ...] --yes')

    def _revoke(self, emails, really):
        from apps.users.models import User
        users = []
        for email in emails:
            try:
                users.append(User.objects.get(email__iexact=email.strip()))
            except User.DoesNotExist:
                raise CommandError(f'No user with email {email!r}')
        for u in users:
            self.stdout.write(f'{"REVOKE" if really else "would revoke"}: {u.email} '
                              f'plan {u.plan} → free, plan_expires_at → none, api_key cleared')
        if not really:
            self.stdout.write('Dry run — nothing written. Add --yes to apply.')
            return
        with transaction.atomic():
            for u in users:
                u.plan = 'free'
                u.plan_expires_at = None
                u.payment_method = None
                u.api_key = None
                u.save(update_fields=['plan', 'plan_expires_at', 'payment_method', 'api_key', 'updated_at'])
        self.stdout.write(self.style.SUCCESS(f'Revoked {len(users)} account(s).'))
