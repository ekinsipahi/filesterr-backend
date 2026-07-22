"""
Admin notifications for revenue events (new subscribers). Never raise.
"""
import logging
from datetime import datetime

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)

_PRICES = {
    'premium': {'monthly': 4.99,  'annual': 47.88},
    'pro':     {'monthly': 9.99,  'annual': 95.88},
    'promax':  {'monthly': 19.99, 'annual': 191.88},
}
_PLAN_NAMES = {'premium': 'Premium', 'pro': 'Pro', 'promax': 'Pro Max'}
_PROVIDER_NAMES = {'crypto': 'Crypto', 'card': 'Card (Paddle)', 'stripe': 'Card (Paddle)'}

_PLAN_PERKS = {
    'premium': ['100 GB storage', '5 GB per file', 'Files kept forever — never auto-deleted',
                'No ads', 'Password-protected & one-time links', 'Full download analytics'],
    'pro':     ['500 GB storage', '20 GB per file', 'Files kept forever — never auto-deleted',
                'No ads', 'Password protection & custom links', 'Full analytics + visitor insights'],
    'promax':  ['2 TB storage', '50 GB per file', 'Files kept forever — never auto-deleted',
                'No ads', 'Everything in Pro', 'Priority processing'],
}


def notify_user_plan_activated(user, plan, billing, expires_at=None, provider='card'):
    """Welcome/activation email to the CUSTOMER when their plan goes live. Never raises."""
    try:
        email = getattr(user, 'email', '')
        if not email:
            return
        frontend = getattr(settings, 'FRONTEND_URL', 'https://filesterr.com')
        plan_name = _PLAN_NAMES.get(plan, str(plan).title())
        billing_label = 'yearly' if billing in ('annual', 'yearly') else 'monthly'

        renew_line = 'Cancel anytime from your dashboard.'
        if expires_at:
            try:
                renew_line = f'Renews {expires_at:%b %d, %Y} · {billing_label} · cancel anytime.'
            except Exception:
                pass

        html = render_to_string('emails/plan_activated.html', {
            'plan_name':    plan_name,
            'perks':        _PLAN_PERKS.get(plan, ['Files kept forever', 'No ads', 'More storage']),
            'renew_line':   renew_line,
            'dashboard_url': f'{frontend}/dashboard',
            'frontend_url': frontend,
            'year':         datetime.now().year,
        })
        send_mail(
            subject=f'🎉 Welcome to Filesterr {plan_name} — your plan is active',
            message=(
                f"You're on Filesterr {plan_name}! Your plan is active.\n\n"
                f'{renew_line}\n\nDashboard: {frontend}/dashboard'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            html_message=html,
            fail_silently=True,
        )
    except Exception:
        logger.exception('plan-activated email failed for user %s', getattr(user, 'pk', '?'))


def notify_admin_new_subscriber(user, plan, billing, provider, amount=None):
    """Email the admin when someone becomes a paying subscriber. Never raises."""
    try:
        to = getattr(settings, 'SUPPORT_NOTIFY_EMAIL', '')
        if not to:
            return

        billing_label = 'Yearly' if billing in ('annual', 'yearly') else 'Monthly'
        if amount is None:
            amount = _PRICES.get(plan, {}).get('annual' if billing_label == 'Yearly' else 'monthly', 0)
        plan_name = _PLAN_NAMES.get(plan, str(plan).title())
        provider_name = _PROVIDER_NAMES.get(provider, str(provider).title())

        html = render_to_string('emails/admin_new_subscriber.html', {
            'plan_name':     plan_name,
            'billing':       billing_label,
            'amount':        f'{float(amount):.2f}',
            'user_email':    getattr(user, 'email', '(unknown)'),
            'provider':      provider_name,
            'year':          datetime.now().year,
        })
        send_mail(
            subject=f'💸 New subscriber on Filesterr — {plan_name} ({billing_label}) ${float(amount):.2f}',
            message=(
                f'New subscriber on Filesterr! 🎉\n\n'
                f'Customer: {getattr(user, "email", "?")}\n'
                f'Plan:     {plan_name} · {billing_label}\n'
                f'Amount:   ${float(amount):.2f}\n'
                f'Via:      {provider_name}'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[to],
            html_message=html,
            fail_silently=True,
        )
    except Exception:
        logger.exception('admin new-subscriber notification failed for user %s', getattr(user, 'pk', '?'))
