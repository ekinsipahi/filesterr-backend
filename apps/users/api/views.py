import secrets

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.users.services import (
    EmailVerificationService,
    OAuthService,
    PasswordResetService,
    TokenService,
)
from .serializers import (
    ForgotPasswordSerializer,
    LoginSerializer,
    OAuthCallbackSerializer,
    RegisterSerializer,
    ResetPasswordSerializer,
    UserSerializer,
    VerifyEmailSerializer,
)


# ── Standard auth ─────────────────────────────────────────────────────────────

class RegisterView(generics.CreateAPIView):
    """POST /api/v1/auth/register/"""
    serializer_class   = RegisterSerializer
    permission_classes = [permissions.AllowAny]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        try:
            EmailVerificationService.send_verification_email(user)
        except Exception:
            pass

        # Auto-claim any anonymous files uploaded before registration
        from django.conf import settings as _s
        from apps.files.services import claim_anon_files
        claim_anon_files(
            user,
            visitor_id=request.COOKIES.get(_s.VISITOR_COOKIE_NAME, ''),
            fp_hash=getattr(request, 'fingerprint', ''),
        )

        tokens = TokenService.make_pair(user)
        return Response(
            {
                'user':                  UserSerializer(user).data,
                'tokens':                tokens,
                'requires_verification': True,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(TokenObtainPairView):
    """POST /api/v1/auth/login/  → { access, refresh }"""
    serializer_class   = LoginSerializer
    permission_classes = [permissions.AllowAny]


class TokenRefreshAPIView(TokenRefreshView):
    """POST /api/v1/auth/token/refresh/"""
    permission_classes = [permissions.AllowAny]


class MeView(generics.RetrieveUpdateAPIView):
    """GET/PATCH /api/v1/auth/me/"""
    serializer_class   = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user


class ResendVerificationView(APIView):
    """POST /api/v1/auth/resend-verification/"""
    permission_classes = [permissions.IsAuthenticated]
    _COOLDOWN = 900  # 15 minutes

    def post(self, request):
        from django.core.cache import cache
        user = request.user
        if user.is_email_verified:
            return Response({'message': 'Email is already verified.'})
        cache_key = f'resend_verify:{user.pk}'
        if cache.get(cache_key):
            return Response(
                {'error': 'Please wait 15 minutes before requesting another email.'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        try:
            EmailVerificationService.send_verification_email(user)
        except Exception:
            pass
        cache.set(cache_key, True, self._COOLDOWN)
        return Response({'message': 'Verification email sent.'})


class VerifyEmailView(APIView):
    """
    GET /api/v1/auth/verify-email/?token=XXX
    Emaili doğrular ve JWT döndürür.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        serializer = VerifyEmailSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        try:
            user   = EmailVerificationService.verify_email(serializer.validated_data['token'])
            tokens = TokenService.make_pair(user)
            return Response({
                'message': 'Email verified successfully.',
                'user':    UserSerializer(user).data,
                'tokens':  tokens,
            })
        except ValueError as e:
            return Response(
                {'error': {'code': 'invalid_token', 'message': str(e)}},
                status=status.HTTP_400_BAD_REQUEST,
            )


# ── OAuth ─────────────────────────────────────────────────────────────────────

class OAuthRedirectView(APIView):
    """
    GET /api/v1/auth/{provider}/redirect/
    Frontend bu URL'den auth_url alır, kullanıcıyı oraya yönlendirir.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, provider):
        try:
            state    = secrets.token_urlsafe(16)
            auth_url = OAuthService.get_redirect_url(provider, state)
            return Response({'auth_url': auth_url, 'state': state})
        except ValueError as e:
            return Response(
                {'error': {'code': 'bad_request', 'message': str(e)}},
                status=status.HTTP_400_BAD_REQUEST,
            )


class OAuthCallbackView(APIView):
    """
    POST /api/v1/auth/{provider}/callback/
    Body: { code, state }
    Response: { access, refresh, user }
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, provider):
        serializer = OAuthCallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            tokens, is_new_user = OAuthService.handle_callback(
                provider_name=provider,
                code=serializer.validated_data['code'],
            )
            from rest_framework_simplejwt.tokens import AccessToken
            from django.contrib.auth import get_user_model
            from django.conf import settings as _s
            User  = get_user_model()
            at    = AccessToken(tokens['access'])
            user  = User.objects.get(pk=at['user_id'])

            if is_new_user:
                from apps.files.services import claim_anon_files
                claim_anon_files(
                    user,
                    visitor_id=request.COOKIES.get(_s.VISITOR_COOKIE_NAME, ''),
                    fp_hash=getattr(request, 'fingerprint', ''),
                )

            return Response({'tokens': tokens, 'user': UserSerializer(user).data})
        except ValueError as e:
            return Response(
                {'error': {'code': 'oauth_error', 'message': str(e)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            return Response(
                {'error': {'code': 'oauth_error', 'message': 'OAuth failed. Please try again.'}},
                status=status.HTTP_502_BAD_GATEWAY,
            )


# ── Password reset ────────────────────────────────────────────────────────────

class ForgotPasswordView(APIView):
    """
    POST /api/v1/auth/forgot-password/
    Body: { email }
    Her zaman 200 döner (timing attack önlemi).
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            PasswordResetService.send_reset_email(serializer.validated_data['email'])
        except Exception:
            pass
        return Response({
            'message': 'If that email exists, a reset link has been sent.'
        })


class ResetPasswordView(APIView):
    """
    POST /api/v1/auth/reset-password/
    Body: { token, password }
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            PasswordResetService.reset_password(
                token=serializer.validated_data['token'],
                new_password=serializer.validated_data['password'],
            )
            return Response({'message': 'Password reset successfully.'})
        except ValueError as e:
            return Response(
                {'error': {'code': 'invalid_token', 'message': str(e)}},
                status=status.HTTP_400_BAD_REQUEST,
            )


_API_KEY_PLANS = {'pro', 'promax'}


class ApiKeyView(APIView):
    """
    GET    /api/v1/auth/api-key/  — return current key (null if none)
    POST   /api/v1/auth/api-key/  — generate / regenerate (Pro / Pro Max only)
    DELETE /api/v1/auth/api-key/  — revoke
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response({'api_key': request.user.api_key})

    def post(self, request):
        if request.user.plan not in _API_KEY_PLANS:
            return Response(
                {'error': 'API access requires a Pro or Pro Max plan.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        key = f'fstr_{secrets.token_urlsafe(48)}'
        request.user.api_key = key
        request.user.save(update_fields=['api_key'])
        return Response({'api_key': key}, status=status.HTTP_201_CREATED)

    def delete(self, request):
        request.user.api_key = None
        request.user.save(update_fields=['api_key'])
        return Response(status=status.HTTP_204_NO_CONTENT)
