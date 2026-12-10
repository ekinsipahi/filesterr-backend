"""
Payout rules (owner 2026-12-10; same rules as Linksterr's payouts).

  balance          confirmed earnings − paid − still open; never below 0, rounded down to the cent
  minimum          $5 on Free, $2 on a paid plan (PAYOUT_MIN_USD); a method may add its own higher minimum
  one at a time    a new request needs the previous one paid or rejected
  who              active accounts with a verified email; only live, final earnings count

Every request is made inside a transaction that locks the user's row, so two clicks (or two tabs)
can never both pass the balance and "already open" checks.
"""
import ipaddress
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Sum

from apps.promoted import linksterr
from apps.promoted.earnings_views import PREMIUM_PLANS, payout_min
from apps.promoted.models import UploaderEarning

from .models import PayoutMethod, PayoutRequest, PayoutSettings, PayoutSettingsHistory

CENT = Decimal('0.01')


class PayoutError(Exception):
    """Carries a stable code; the site shows the matching translated text."""

    def __init__(self, code: str, **data):
        super().__init__(code)
        self.code = code
        self.data = data


def _sum(qs, field) -> Decimal:
    return qs.aggregate(s=Sum(field))['s'] or Decimal('0')


def _ip(request):
    ip = getattr(request, 'client_ip', '') or ''
    try:
        ipaddress.ip_address(ip)
        return ip
    except ValueError:
        return None


def is_live(user) -> bool:
    """Payouts mean something only once Linksterr pays for real (shadow mode shows no money)."""
    return bool(linksterr.stored_rates().get('live')) or UploaderEarning.objects.filter(owner=user, live=True).exists()


def balance(user) -> dict:
    confirmed = _sum(UploaderEarning.objects.filter(owner=user, live=True, final=True), 'amount_usd')
    mine = PayoutRequest.objects.filter(user=user)
    paid = _sum(mine.filter(status=PayoutRequest.PAID), 'amount')
    open_ = _sum(mine.filter(status__in=PayoutRequest.OPEN), 'amount')
    available = max(Decimal('0'), confirmed - paid - open_).quantize(CENT, rounding=ROUND_DOWN)
    return {'confirmed': confirmed.quantize(CENT, rounding=ROUND_DOWN), 'paid': paid, 'open': open_,
            'available': available}


def minimum(user, method=None) -> Decimal:
    base = payout_min(user.plan)
    if method is not None and method.min_amount > base:
        return method.min_amount
    return base


def blocked_reason(user, settings_row=None, bal=None):
    """Why the request button is off right now (None = it can be used). Same order as request_payout."""
    if not user.is_active:
        return 'account_inactive'
    if not user.is_email_verified:
        return 'email_unverified'
    if not is_live(user):
        return 'not_live'
    ps = settings_row
    if ps is None or ps.method is None or not ps.method.is_active or not ps.account:
        return 'method_required'
    if PayoutRequest.objects.filter(user=user, status__in=PayoutRequest.OPEN).exists():
        return 'request_open'
    bal = bal or balance(user)
    if bal['available'] < minimum(user, ps.method):
        return 'below_minimum'
    return None


def save_settings(user, method_code: str, account: str, request=None) -> PayoutSettings:
    method = PayoutMethod.objects.filter(code=(method_code or '').strip(), is_active=True).first()
    if method is None:
        raise PayoutError('method_unavailable')
    account = (account or '').strip()
    err = method.validate_account(account)
    if err:
        raise PayoutError(err)
    with transaction.atomic():
        ps, _ = PayoutSettings.objects.select_for_update().get_or_create(user=user)
        old_method = ps.method.code if ps.method else ''
        if old_method != method.code or ps.account != account:
            PayoutSettingsHistory.objects.create(
                user=user, old_method=old_method, new_method=method.code,
                old_account=ps.account, new_account=account,
                ip_address=_ip(request) if request else None,
                user_agent=(request.META.get('HTTP_USER_AGENT', '') if request else '')[:255],
            )
        ps.method = method
        ps.account = account
        ps.save()
    return ps


def _amount(raw, available: Decimal) -> Decimal:
    if raw in (None, ''):
        return available
    try:
        amount = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        raise PayoutError('invalid_amount')
    if not amount.is_finite():
        raise PayoutError('invalid_amount')
    return amount.quantize(CENT, rounding=ROUND_DOWN)


def request_payout(user, amount=None, request=None) -> PayoutRequest:
    User = get_user_model()
    with transaction.atomic():
        # One request at a time per user: concurrent calls queue on this row lock.
        user = User.objects.select_for_update().get(pk=user.pk)
        ps = PayoutSettings.objects.select_related('method').filter(user=user).first()
        bal = balance(user)
        reason = blocked_reason(user, ps, bal)
        if reason and reason != 'below_minimum':
            raise PayoutError(reason)
        value = _amount(amount, bal['available'])
        floor = minimum(user, ps.method)
        if value <= 0 or value < floor:
            raise PayoutError('below_minimum', minimum=str(floor), available=str(bal['available']))
        if value > bal['available']:
            raise PayoutError('insufficient_balance', available=str(bal['available']))
        pr = PayoutRequest.objects.create(
            user=user, amount=value, method=ps.method.code, method_label=ps.method.label, account=ps.account,
            is_priority=user.plan in PREMIUM_PLANS, ip_address=_ip(request) if request else None,
        )
        from .notifications import notify_admin_new_request
        transaction.on_commit(lambda: notify_admin_new_request(pr))
    return pr


def mask(account: str) -> str:
    a = account or ''
    if len(a) <= 8:
        return a[:2] + '…' if len(a) > 2 else a
    return f'{a[:4]}…{a[-4:]}'
