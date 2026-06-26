"""
Auth service — view'lardan iş mantığını ayırır.
View → Service → Model/Cache
"""
import logging
import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

logger = logging.getLogger(__name__)

from .models import UserToken
from .oauth import get_provider, OAuthUserInfo

User = get_user_model()

_RESET_TTL    = settings.PASSWORD_RESET_TTL
_VERIFY_TTL   = 86400   # 24 hours
_FRONTEND_URL = settings.FRONTEND_URL


class TokenService:
    """JWT token üretimi — tek yer."""

    @staticmethod
    def make_pair(user) -> dict:
        refresh = RefreshToken.for_user(user)
        return {
            'access':  str(refresh.access_token),
            'refresh': str(refresh),
        }


class EmailVerificationService:
    """
    Email doğrulama flow:
      1. Kayıt sonrası send_verification_email() çağrılır
      2. Kullanıcı email'deki linke tıklar → GET /api/v1/auth/verify-email/?token=X
      3. verify_email(token) ile doğrulama tamamlanır
    """

    @staticmethod
    def send_verification_email(user) -> None:
        token = secrets.token_urlsafe(48)
        UserToken.objects.filter(
            user=user, token_type=UserToken.TokenType.EMAIL_VERIFY, used=False
        ).delete()
        UserToken.objects.create(
            user=user,
            token=token,
            token_type=UserToken.TokenType.EMAIL_VERIFY,
            expires_at=timezone.now() + timedelta(seconds=_VERIFY_TTL),
        )

        verify_url = f'{_FRONTEND_URL}/verify-email?token={token}'

        html = render_to_string('emails/verify_email.html', {
            'username':    user.username or '',
            'verify_url':  verify_url,
            'frontend_url': _FRONTEND_URL,
            'year':        datetime.now().year,
        })

        try:
            send_mail(
                subject='Verify your Filesterr email',
                message=f'Verify your email: {verify_url}\n\nExpires in 24 hours.',
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html,
                fail_silently=False,
            )
        except Exception as exc:
            logger.error('Verification email failed for %s: %s', user.email, exc)
            raise

    @staticmethod
    def verify_email(token: str) -> User:
        try:
            ut = UserToken.objects.select_related('user').get(
                token=token,
                token_type=UserToken.TokenType.EMAIL_VERIFY,
                used=False,
                expires_at__gt=timezone.now(),
            )
        except UserToken.DoesNotExist:
            raise ValueError('Invalid or expired verification link.')

        user = ut.user
        ut.used = True
        ut.save(update_fields=['used'])

        if not user.is_email_verified:
            user.is_email_verified = True
            user.save(update_fields=['is_email_verified', 'updated_at'])

        return user


class OAuthService:
    """
    OAuth flow:
      1. Frontend → GET /auth/{provider}/redirect/  → auth_url al
      2. Kullanıcı provider'da oturum açar
      3. Provider → frontend callback URL'e code gönderir
      4. Frontend → POST /auth/{provider}/callback/  → { code } gönderir
      5. Biz token üretip döneriz
    """

    @staticmethod
    def get_redirect_url(provider_name: str, state: str) -> str:
        provider = get_provider(provider_name)
        return provider.get_auth_url(state)

    @staticmethod
    def handle_callback(provider_name: str, code: str) -> tuple[dict, bool]:
        """Returns (tokens, is_new_user)."""
        provider  = get_provider(provider_name)
        token     = provider.exchange_code(code)
        info: OAuthUserInfo = provider.get_user_info(token)

        if not info.email:
            raise ValueError('Could not retrieve email from OAuth provider.')

        user, created = OAuthService._get_or_create_user(info)
        return TokenService.make_pair(user), created

    @staticmethod
    def _get_or_create_user(info: OAuthUserInfo) -> tuple:
        try:
            user = User.objects.get(provider=info.provider, provider_id=info.provider_id)
            OAuthService._sync_profile(user, info)
            return user, False
        except User.DoesNotExist:
            pass

        try:
            user = User.objects.get(email=info.email)
            if not user.provider_id:
                user.provider    = info.provider
                user.provider_id = info.provider_id
            OAuthService._sync_profile(user, info)
            return user, False
        except User.DoesNotExist:
            pass

        user = User.objects.create_oauth_user(
            email=info.email,
            provider=info.provider,
            provider_id=info.provider_id,
            avatar_url=info.avatar_url,
        )
        return user, True

    @staticmethod
    def _sync_profile(user: User, info: OAuthUserInfo):
        changed = False
        if info.avatar_url and not user.avatar_url:
            user.avatar_url = info.avatar_url
            changed = True
        if not user.is_email_verified:
            user.is_email_verified = True
            changed = True
        if changed:
            user.save(update_fields=['avatar_url', 'is_email_verified', 'updated_at'])


class PasswordResetService:
    """
    Forgot / Reset password flow:
      1. POST /auth/forgot-password/  { email }
        → token üret, Redis'e kaydet, email gönder
      2. POST /auth/reset-password/   { token, password }
        → token geçerliyse şifreyi değiştir
    """

    @staticmethod
    def send_reset_email(email: str) -> None:
        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            return

        token = secrets.token_urlsafe(48)
        UserToken.objects.filter(
            user=user, token_type=UserToken.TokenType.PASSWORD_RESET, used=False
        ).delete()
        UserToken.objects.create(
            user=user,
            token=token,
            token_type=UserToken.TokenType.PASSWORD_RESET,
            expires_at=timezone.now() + timedelta(seconds=_RESET_TTL),
        )

        reset_url = f'{_FRONTEND_URL}/reset-password?token={token}'

        html = render_to_string('emails/password_reset.html', {
            'reset_url':   reset_url,
            'frontend_url': _FRONTEND_URL,
            'year':        datetime.now().year,
        })

        try:
            send_mail(
                subject='Reset your Filesterr password',
                message=f'Reset your password: {reset_url}\n\nExpires in 1 hour.',
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[email],
                html_message=html,
                fail_silently=False,
            )
        except Exception as exc:
            logger.error('Password reset email failed for %s: %s', email, exc)
            raise

    @staticmethod
    def reset_password(token: str, new_password: str) -> None:
        try:
            ut = UserToken.objects.select_related('user').get(
                token=token,
                token_type=UserToken.TokenType.PASSWORD_RESET,
                used=False,
                expires_at__gt=timezone.now(),
            )
        except UserToken.DoesNotExist:
            raise ValueError('Invalid or expired reset token.')

        user = ut.user
        ut.used = True
        ut.save(update_fields=['used'])

        user.set_password(new_password)
        user.save(update_fields=['password', 'updated_at'])
