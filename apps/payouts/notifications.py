"""Payout emails. Plain text, never raise (a mail outage must not block a payout or its status change)."""
import logging

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def notify_admin_new_request(pr) -> None:
    to = getattr(settings, 'SUPPORT_NOTIFY_EMAIL', '')
    if not to:
        return
    try:
        send_mail(
            subject=f'Payout request on Filesterr: ${pr.amount} via {pr.method_label or pr.method}'
                    f'{" (priority)" if pr.is_priority else ""}',
            message=(
                f'New payout request.\n\n'
                f'User:    {pr.user.email}\n'
                f'Plan:    {pr.user.plan}\n'
                f'Amount:  ${pr.amount}\n'
                f'Method:  {pr.method_label or pr.method}\n'
                f'Account: {pr.account}\n\n'
                f'Review it in the admin: Payouts → Payout requests.'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[to],
            fail_silently=True,
        )
    except Exception as e:   # noqa: BLE001
        logger.error('payout admin notification failed: %s', e)


def notify_user_status(pr) -> None:
    try:
        site = getattr(settings, 'SITE_URL', 'https://filesterr.com').rstrip('/')
        if pr.status == pr.PAID:
            subject = f'Your Filesterr payout of ${pr.amount} was sent'
            body = (f'Your payout of ${pr.amount} via {pr.method_label or pr.method} has been sent.\n'
                    + (f'Reference: {pr.tx_hash}\n' if pr.tx_hash else '')
                    + f'\nSee it in your dashboard: {site}/dashboard')
        else:
            subject = 'Your Filesterr payout request was not approved'
            body = (f'Your payout request of ${pr.amount} was not approved, and the amount is back in your balance.\n'
                    + (f'Reason: {pr.note}\n' if pr.note else '')
                    + f'\nDetails in your dashboard: {site}/dashboard')
        send_mail(subject=subject, message=body, from_email=settings.DEFAULT_FROM_EMAIL,
                  recipient_list=[pr.user.email], fail_silently=True)
    except Exception as e:   # noqa: BLE001
        logger.error('payout user notification failed: %s', e)
