"""
NOWPayments crypto payment integration.

Docs: https://documenter.getpostman.com/view/7907941/2s93JusNJt
"""
import hashlib
import hmac
import json
import logging
from datetime import timedelta

import requests
from django.conf import settings
from django.utils import timezone

from .models import Payment, WebhookLog

logger = logging.getLogger(__name__)

# ── Plan prices ───────────────────────────────────────────────────────────────

PLAN_PRICES = {
    'premium': {'monthly': 4.99,  'annual': 3.99},
    'pro':     {'monthly': 9.99,  'annual': 7.99},
    'promax':  {'monthly': 19.99, 'annual': 15.99},
}

# ── NOWPayments ───────────────────────────────────────────────────────────────

_SANDBOX_BASE = 'https://api-sandbox.nowpayments.io/v1'
_LIVE_BASE    = 'https://api.nowpayments.io/v1'

TERMINAL_STATUSES = {'finished', 'failed', 'expired', 'refunded'}


def _api_base() -> str:
    return _SANDBOX_BASE if getattr(settings, 'NOWPAYMENTS_SANDBOX', True) else _LIVE_BASE


def _headers() -> dict:
    return {
        'x-api-key': settings.NOWPAYMENTS_API_KEY,
        'Content-Type': 'application/json',
    }


def create_invoice(payment: Payment) -> dict:
    """
    Create a NOWPayments invoice and return the response JSON.
    Raises on HTTP error or missing invoice_url.
    """
    price = float(payment.amount_usd)
    site  = getattr(settings, 'SITE_URL', 'https://filesterr.com')

    payload = {
        'price_amount':     price,
        'price_currency':   'usd',
        'order_id':         str(payment.id),
        'order_description': f'Filesterr {payment.plan.capitalize()} — {payment.billing_period}',
        'ipn_callback_url': f'{site}/api/v1/payments/webhook/',
        'success_url':      f'{site}/checkout/success?payment_id={payment.id}',
        'cancel_url':       f'{site}/checkout?plan={payment.plan}&billing={payment.billing_period}',
    }

    resp = requests.post(
        f'{_api_base()}/invoice',
        json=payload,
        headers=_headers(),
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()

    if 'invoice_url' not in data:
        raise ValueError(f'NOWPayments invoice missing invoice_url: {data}')

    return data


def verify_ipn_signature(raw_body: bytes, sig_header: str) -> bool:
    """
    Verify NOWPayments IPN HMAC-SHA512 signature.
    Header name: x-nowpayments-sig
    """
    secret = getattr(settings, 'NOWPAYMENTS_IPN_SECRET', '')
    if not secret:
        # SECURITY: fail CLOSED. Skipping verification let a forged IPN activate
        # a paid plan whenever the secret was missing from the environment.
        if getattr(settings, 'DEBUG', False):
            logger.warning('NOWPAYMENTS_IPN_SECRET not set — DEBUG only: skipping IPN verification')
            return True
        logger.error('NOWPAYMENTS_IPN_SECRET not set — rejecting IPN')
        return False
    if not sig_header:
        return False

    try:
        body_dict  = json.loads(raw_body)
        sorted_str = json.dumps(
            dict(sorted(body_dict.items())),
            separators=(',', ':'),
        )
        expected = hmac.new(
            secret.encode(),
            sorted_str.encode(),
            hashlib.sha512,
        ).hexdigest()
        return hmac.compare_digest(expected, sig_header)
    except Exception:
        logger.exception('IPN signature verification failed')
        return False


def activate_plan(payment: Payment):
    """
    Upgrade the user's plan and set expiry.
    Called when NOWPayments reports payment finished/confirmed.
    """
    from apps.users.models import User

    now = timezone.now()
    days = 395 if payment.billing_period == 'annual' else 31

    user = payment.user
    # Capture BEFORE upgrade so renewals don't trigger the "new subscriber" email.
    was_new = user.plan in ('free', 'anonymous') or not user.plan_expires_at or user.plan_expires_at < now

    # Extend, don't reset: if the same plan is still active, add time on top of
    # the remaining period instead of throwing it away. Lapsed/new → start now.
    same_plan = user.plan == payment.plan
    base = user.plan_expires_at if (same_plan and user.plan_expires_at and user.plan_expires_at > now) else now

    user.plan            = payment.plan
    user.plan_expires_at = base + timedelta(days=days)
    user.payment_method  = User.PaymentMethod.CRYPTO
    user.save(update_fields=['plan', 'plan_expires_at', 'payment_method'])

    # Re-subscribed (possibly mid-grace) → restore grace-held files to forever.
    from apps.files.services import revert_downgrade_grace
    revert_downgrade_grace(user)

    payment.status       = Payment.Status.FINISHED
    payment.activated_at = now
    payment.expires_at   = user.plan_expires_at
    payment.save(update_fields=['status', 'activated_at', 'expires_at'])

    logger.info(
        'Plan activated: user=%s plan=%s expires=%s',
        user.id, payment.plan, user.plan_expires_at,
    )

    if was_new:
        from apps.payments.notifications import notify_admin_new_subscriber, notify_user_plan_activated
        notify_admin_new_subscriber(user, payment.plan, payment.billing_period, 'crypto', payment.amount_usd)
        notify_user_plan_activated(user, payment.plan, payment.billing_period, user.plan_expires_at, 'crypto')


class NOWPaymentsService:

    @staticmethod
    def create_payment(user, plan: str, billing_period: str) -> dict:
        """
        Create a Payment record + NOWPayments invoice.
        Returns {'payment_id': str, 'invoice_url': str}.
        """
        prices = PLAN_PRICES.get(plan)
        if not prices:
            raise ValueError(f'Unknown plan: {plan}')
        if billing_period not in ('monthly', 'annual'):
            raise ValueError(f'Invalid billing_period: {billing_period}')

        amount = prices[billing_period]

        payment = Payment.objects.create(
            user           = user,
            plan           = plan,
            billing_period = billing_period,
            amount_usd     = amount,
        )

        try:
            data = create_invoice(payment)
        except Exception:
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=['status'])
            raise

        payment.provider_pay_id  = str(data.get('id', ''))
        payment.provider_order_id = str(payment.id)
        payment.status           = Payment.Status.WAITING
        payment.save(update_fields=['provider_pay_id', 'provider_order_id', 'status'])

        return {
            'payment_id':  str(payment.id),
            'invoice_url': data['invoice_url'],
        }

    @staticmethod
    def handle_ipn(raw_body: bytes, sig_header: str, ip_address: str | None = None) -> bool:
        """
        Process an IPN webhook from NOWPayments.
        Logs every call to WebhookLog before any processing.
        Returns True if processed successfully.
        """
        # ── Parse payload first so we can log regardless of outcome ──────────
        try:
            payload   = json.loads(raw_body)
            order_id  = payload.get('order_id', '')
            np_status = payload.get('payment_status', '')
            np_pay_id = str(payload.get('payment_id', ''))
        except Exception:
            payload   = {}
            order_id  = ''
            np_status = ''
            np_pay_id = ''

        sig_ok = verify_ipn_signature(raw_body, sig_header)

        # ── Create log entry (always, before any processing) ─────────────────
        log = WebhookLog.objects.create(
            order_id        = order_id,
            provider_pay_id = np_pay_id,
            np_status       = np_status,
            signature_valid = sig_ok,
            payload         = payload,
            ip_address      = ip_address,
        )

        if not sig_ok:
            log.error = 'Signature mismatch'
            log.save(update_fields=['error'])
            logger.warning('IPN signature mismatch — rejecting webhook id=%s', log.id)
            return False

        if not payload:
            log.error = 'Empty or unparseable body'
            log.save(update_fields=['error'])
            return False

        try:
            payment = Payment.objects.get(id=order_id)
        except Payment.DoesNotExist:
            log.error = f'No payment found for order_id={order_id}'
            log.save(update_fields=['error'])
            logger.warning('IPN for unknown payment order_id=%s', order_id)
            return False

        if payment.status in TERMINAL_STATUSES:
            log.processed = True
            log.save(update_fields=['processed'])
            return True  # already processed, not an error

        # Map NOWPayments status → our status
        status_map = {
            'waiting':        Payment.Status.WAITING,
            'confirming':     Payment.Status.CONFIRMING,
            'confirmed':      Payment.Status.CONFIRMED,
            'sending':        Payment.Status.CONFIRMING,
            'partially_paid': Payment.Status.CONFIRMED,
            'finished':       Payment.Status.FINISHED,
            'failed':         Payment.Status.FAILED,
            'refunded':       Payment.Status.REFUNDED,
            'expired':        Payment.Status.EXPIRED,
        }

        new_status = status_map.get(np_status)
        if not new_status:
            log.error = f'Unknown NOWPayments status: {np_status}'
            log.save(update_fields=['error'])
            logger.warning('Unknown NOWPayments status: %s', np_status)
            return True

        if np_pay_id and not payment.provider_pay_id:
            payment.provider_pay_id = np_pay_id
            payment.save(update_fields=['provider_pay_id'])

        if new_status in (Payment.Status.CONFIRMED, Payment.Status.FINISHED):
            activate_plan(payment)
        else:
            payment.status = new_status
            payment.save(update_fields=['status'])

        log.processed = True
        log.save(update_fields=['processed'])
        return True

    @staticmethod
    def get_payment_status(payment_id: str, user) -> dict | None:
        try:
            payment = Payment.objects.get(id=payment_id, user=user)
        except Payment.DoesNotExist:
            return None
        return {
            'payment_id':     str(payment.id),
            'plan':           payment.plan,
            'billing_period': payment.billing_period,
            'amount_usd':     float(payment.amount_usd),
            'status':         payment.status,
            'activated_at':   payment.activated_at.isoformat() if payment.activated_at else None,
            'expires_at':     payment.expires_at.isoformat() if payment.expires_at else None,
        }
