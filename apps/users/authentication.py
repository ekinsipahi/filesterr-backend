"""
Custom JWT authentication that enforces plan expiry on every request.

If a paid user's plan_expires_at is in the past the plan is immediately
downgraded to 'free' in the database so all subsequent requests see the
correct plan — no stale in-memory state.
"""
import logging

from django.utils import timezone
from rest_framework_simplejwt.authentication import JWTAuthentication

logger = logging.getLogger(__name__)

_PAID_PLANS = frozenset({'premium', 'pro', 'promax'})


class ExpiryAwareJWTAuthentication(JWTAuthentication):
    """
    Drop-in replacement for JWTAuthentication.
    After resolving the user from the token it checks whether the paid
    subscription has expired and downgrades to free if so.
    """

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if user is None:
            return user

        if user.plan in _PAID_PLANS and user.plan_expires_at is not None:
            if user.plan_expires_at <= timezone.now():
                logger.info(
                    'Plan expired for user %s (%s, expired %s) — downgrading to free',
                    user.pk, user.plan, user.plan_expires_at,
                )
                user.plan = 'free'
                user.plan_expires_at = None
                user.save(update_fields=['plan', 'plan_expires_at', 'updated_at'])
                # Give their formerly-forever files a grace window instead of
                # letting the next cleanup run delete them immediately.
                from apps.files.services import apply_downgrade_grace
                apply_downgrade_grace(user)

        return user
