"""
Paddle Billing webhook handler + Customer Portal helper.

Signature verification:
  Header: Paddle-Signature: ts=<timestamp>;h1=<hex>
  Signed string: "{ts}:{raw_body}"
  Algorithm: HMAC-SHA256 with PADDLE_WEBHOOK_SECRET
"""
import hashlib
import hmac
import logging
from datetime import datetime, timezone as dt_tz

import requests as http
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

VALID_PLANS  = {'premium', 'pro', 'promax'}
_PADDLE_BASE = 'https://api.paddle.com'


def _paddle_headers() -> dict:
    api_key = getattr(settings, 'PADDLE_API_KEY', '')
    return {
        'Authorization': f'Bearer {api_key}',
        'Content-Type':  'application/json',
    }


# ── Customer Portal ───────────────────────────────────────────────────────────

def get_portal_url(user) -> str | None:
    """
    Generate a Paddle Customer Portal URL for the user.
    The user can cancel, update payment method, and view invoices there.
    Returns the portal URL or None if no active Paddle subscription found.
    """
    from .models import Payment

    api_key = getattr(settings, 'PADDLE_API_KEY', '')
    if not api_key:
        logger.warning('PADDLE_API_KEY not set — cannot generate portal URL')
        return None

    payment = (
        Payment.objects
        .filter(user=user, provider='paddle', status=Payment.Status.FINISHED)
        .filter(provider_pay_id__startswith='sub_')
        .order_by('-created_at')
        .first()
    )
    if not payment:
        logger.info('No Paddle subscription found for user=%s', user.pk)
        return None

    subscription_id = payment.provider_pay_id
    headers = _paddle_headers()

    try:
        # Step 1: get customer_id from subscription
        resp = http.get(
            f'{_PADDLE_BASE}/subscriptions/{subscription_id}',
            headers=headers,
            timeout=15,
        )
        resp.raise_for_status()
        customer_id = resp.json().get('data', {}).get('customer_id', '')
        if not customer_id:
            logger.warning('Paddle subscription %s has no customer_id', subscription_id)
            return None

        # Step 2: create portal session scoped to this subscription
        resp = http.post(
            f'{_PADDLE_BASE}/customers/{customer_id}/portal-sessions',
            json={'subscription_ids': [subscription_id]},
            headers=headers,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json().get('data', {})
        urls = data.get('urls', {})
        return (
            urls.get('general', {}).get('overview')
            or urls.get('overview')
            or data.get('url')
        )
    except Exception:
        logger.exception('Paddle portal session creation failed for user=%s', user.pk)
        return None


# ── Signature ─────────────────────────────────────────────────────────────────

def verify_signature(raw_body: bytes, signature_header: str) -> bool:
    secret = getattr(settings, 'PADDLE_WEBHOOK_SECRET', '')
    if not secret:
        # SECURITY: fail CLOSED — an unsigned webhook can grant any user a plan.
        if getattr(settings, 'DEBUG', False):
            logger.warning('PADDLE_WEBHOOK_SECRET not set — DEBUG only: skipping signature check')
            return True
        logger.error('PADDLE_WEBHOOK_SECRET not set — rejecting webhook')
        return False
    if not signature_header:
        return False

    try:
        parts = dict(part.split('=', 1) for part in signature_header.split(';'))
        ts = parts.get('ts', '')
        h1 = parts.get('h1', '')
        if not ts or not h1:
            logger.warning('Paddle-Signature header malformed: %s', signature_header)
            return False
        # Replay protection: Paddle signs with the current unix time; refuse
        # anything older/newer than 5 minutes so a captured webhook can't be resent.
        import time as _time
        if abs(_time.time() - int(ts)) > 300:
            logger.warning('Paddle-Signature timestamp outside tolerance: ts=%s', ts)
            return False

        signed = f'{ts}:{raw_body.decode()}'
        expected = hmac.new(
            secret.encode(),
            signed.encode(),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, h1)
    except Exception:
        logger.exception('Paddle signature verification error')
        return False


# ── Dispatcher ─────────────────────────────────────────────────────────────────

def handle_event(payload: dict):
    event_type = payload.get('event_type', '')
    data = payload.get('data', {})

    dispatch = {
        'subscription.created':  _on_subscription_created,
        'subscription.updated':  _on_subscription_updated,
        'subscription.canceled': _on_subscription_canceled,
        'transaction.completed': _on_transaction_completed,
    }

    handler = dispatch.get(event_type)
    if handler:
        try:
            handler(data)
        except Exception:
            logger.exception('Paddle event handler failed for event_type=%s', event_type)
            raise
    else:
        logger.debug('Paddle: unhandled event_type=%s', event_type)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_user(custom_data: dict):
    from apps.users.models import User
    user_id = (custom_data or {}).get('user_id')
    if not user_id:
        logger.warning('Paddle webhook: missing user_id in custom_data')
        return None
    try:
        return User.objects.get(pk=user_id)
    except User.DoesNotExist:
        logger.warning('Paddle webhook: user_id=%s not found', user_id)
        return None


def _period_end(data: dict):
    """Return billing period end as aware datetime, or None."""
    period = data.get('current_billing_period') or {}
    ends_at = period.get('ends_at', '')
    if ends_at:
        try:
            return datetime.fromisoformat(ends_at.replace('Z', '+00:00'))
        except (ValueError, TypeError):
            pass
    return None


def _activate(user, plan: str, billing: str, provider_id: str, expires_at=None):
    from datetime import timedelta

    now = timezone.now()
    if expires_at is None:
        expires_at = now + timedelta(days=395 if billing == 'annual' else 31)

    # Capture BEFORE upgrade so renewals/plan-edits don't fire the "new subscriber" email.
    was_new = user.plan in ('free', 'anonymous') or not user.plan_expires_at or user.plan_expires_at < now

    user.plan            = plan
    user.plan_expires_at = expires_at
    user.payment_method  = 'stripe'
    user.save(update_fields=['plan', 'plan_expires_at', 'payment_method'])

    # Re-subscribed (possibly during a grace window) → restore any grace-held
    # files back to forever so a paying customer never loses them.
    from apps.files.services import revert_downgrade_grace
    revert_downgrade_grace(user)

    logger.info(
        'Paddle plan activated: user=%s plan=%s billing=%s expires=%s id=%s',
        user.pk, plan, billing, expires_at, provider_id,
    )
    _log_payment(user, plan, billing, provider_id)

    if was_new:
        from apps.payments.notifications import notify_admin_new_subscriber, notify_user_plan_activated
        notify_admin_new_subscriber(user, plan, billing, 'card')
        notify_user_plan_activated(user, plan, billing, expires_at, 'card')


def _downgrade(user, provider_id: str, reason: str):
    from apps.users.models import User
    user.plan            = User.Plan.FREE
    user.plan_expires_at = None
    user.payment_method  = None
    user.save(update_fields=['plan', 'plan_expires_at', 'payment_method'])
    logger.info('Paddle downgrade: user=%s reason=%s id=%s', user.pk, reason, provider_id)
    # Give formerly-forever files a grace window instead of instant deletion.
    from apps.files.services import apply_downgrade_grace
    apply_downgrade_grace(user)


def reconcile_lapsed_subscription(user) -> str:
    """
    A Paddle/card user's plan_expires_at has passed. Don't trust the webhook
    (it can be missed — e.g. while the backend URL changed); ask Paddle for the
    real subscription status and reconcile:

      active / trialing        → still paying: push plan_expires_at to the true
                                  period end (self-heal the stale date), no email.
      canceled/paused/past_due  → revoke (downgrade + grace).
      subscription 404 / none   → revoke (nothing to bill against).
      API call failed / 5xx     → 'skipped' (transient — retry next run; never
                                  downgrade a payer over a hiccup).

    Returns 'active' | 'downgraded' | 'skipped'.
    """
    from .models import Payment

    api_key = getattr(settings, 'PADDLE_API_KEY', '')
    if not api_key:
        return 'skipped'

    payment = (
        Payment.objects
        .filter(user=user, provider='paddle', status=Payment.Status.FINISHED)
        .filter(provider_pay_id__startswith='sub_')
        .order_by('-created_at')
        .first()
    )
    if not payment:
        # No recurring Paddle subscription on record (e.g. a one-time payment
        # that has now lapsed) → not entitled anymore.
        _downgrade(user, '', 'no_paddle_subscription')
        return 'downgraded'

    sub_id = payment.provider_pay_id
    try:
        resp = http.get(
            f'{_PADDLE_BASE}/subscriptions/{sub_id}',
            headers=_paddle_headers(),
            timeout=15,
        )
    except Exception:
        logger.exception('Paddle reconcile: request failed user=%s sub=%s', user.pk, sub_id)
        return 'skipped'

    if resp.status_code == 404:
        _downgrade(user, sub_id, 'paddle_subscription_404')
        return 'downgraded'
    if resp.status_code >= 500:
        logger.warning('Paddle reconcile: %s from Paddle for sub=%s — skipping', resp.status_code, sub_id)
        return 'skipped'

    try:
        resp.raise_for_status()
        data = resp.json().get('data', {})
    except Exception:
        logger.exception('Paddle reconcile: bad response user=%s sub=%s', user.pk, sub_id)
        return 'skipped'

    sub_status = data.get('status', '')
    if sub_status in ('active', 'trialing'):
        period_end = _period_end(data)
        if period_end:
            user.plan_expires_at = period_end
            user.save(update_fields=['plan_expires_at'])
            # If a prior run had put files into grace, undo it — they're paying.
            from apps.files.services import revert_downgrade_grace
            revert_downgrade_grace(user)
            logger.info('Paddle reconcile: user=%s still active → expiry=%s', user.pk, period_end)
        return 'active'

    # canceled / paused / past_due / anything non-active → revoke
    _downgrade(user, sub_id, sub_status or 'inactive')
    return 'downgraded'


def _log_payment(user, plan: str, billing: str, provider_id: str):
    """Audit trail — reuses the existing Payment model with provider='paddle'."""
    from .models import Payment

    PRICES = {
        'premium': {'monthly': 4.99,  'annual': 47.88},
        'pro':     {'monthly': 9.99,  'annual': 95.88},
        'promax':  {'monthly': 19.99, 'annual': 191.88},
    }
    amount = PRICES.get(plan, {}).get(billing, 0.0)

    Payment.objects.create(
        user           = user,
        plan           = plan,
        billing_period = billing,
        amount_usd     = amount,
        provider       = 'paddle',
        provider_pay_id = provider_id,
        status         = Payment.Status.FINISHED,
        activated_at   = timezone.now(),
    )


# ── Event handlers ────────────────────────────────────────────────────────────

def _on_subscription_created(data: dict):
    sub_id      = data.get('id', '')
    custom_data = data.get('custom_data') or {}
    sub_status  = data.get('status', '')

    if sub_status not in ('active', 'trialing'):
        logger.info('Paddle subscription.created: ignored status=%s', sub_status)
        return

    user = _get_user(custom_data)
    if not user:
        return

    plan    = custom_data.get('plan', '')
    billing = custom_data.get('billing', 'monthly')
    if plan not in VALID_PLANS:
        logger.warning('Paddle subscription.created: invalid plan=%s', plan)
        return

    _activate(user, plan, billing, sub_id, _period_end(data))


def _on_subscription_updated(data: dict):
    sub_id      = data.get('id', '')
    custom_data = data.get('custom_data') or {}
    sub_status  = data.get('status', '')

    user = _get_user(custom_data)
    if not user:
        return

    if sub_status in ('active', 'trialing'):
        plan    = custom_data.get('plan', '')
        billing = custom_data.get('billing', 'monthly')
        if plan not in VALID_PLANS:
            return
        _activate(user, plan, billing, sub_id, _period_end(data))

    elif sub_status in ('canceled', 'paused', 'past_due'):
        _downgrade(user, sub_id, sub_status)


def _on_subscription_canceled(data: dict):
    sub_id      = data.get('id', '')
    custom_data = data.get('custom_data') or {}

    user = _get_user(custom_data)
    if not user:
        return

    _downgrade(user, sub_id, 'canceled')


def _on_transaction_completed(data: dict):
    # Subscription renewals are already handled via subscription.updated — skip them
    if data.get('subscription_id'):
        return

    custom_data = data.get('custom_data') or {}
    txn_id      = data.get('id', '')

    user = _get_user(custom_data)
    if not user:
        return

    plan    = custom_data.get('plan', '')
    billing = custom_data.get('billing', 'monthly')
    if plan not in VALID_PLANS:
        return

    _activate(user, plan, billing, txn_id)
