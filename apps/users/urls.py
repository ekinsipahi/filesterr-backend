from django.urls import path
from .api.views import (
    RegisterView,
    LoginView,
    TokenRefreshAPIView,
    MeView,
    VerifyEmailView,
    ResendVerificationView,
    OAuthRedirectView,
    OAuthCallbackView,
    ForgotPasswordView,
    ResetPasswordView,
    ApiKeyView,
)

urlpatterns = [
    # Standard
    path('register/',       RegisterView.as_view(),        name='auth-register'),
    path('login/',          LoginView.as_view(),           name='auth-login'),
    path('token/refresh/',  TokenRefreshAPIView.as_view(), name='auth-token-refresh'),
    path('me/',             MeView.as_view(),              name='auth-me'),

    # Email verification
    path('verify-email/',          VerifyEmailView.as_view(),          name='auth-verify-email'),
    path('resend-verification/',   ResendVerificationView.as_view(),   name='auth-resend-verification'),

    # OAuth  →  /api/v1/auth/google/redirect/  &  /api/v1/auth/google/callback/
    path('<str:provider>/redirect/', OAuthRedirectView.as_view(), name='oauth-redirect'),
    path('<str:provider>/callback/', OAuthCallbackView.as_view(), name='oauth-callback'),

    # Password reset
    path('forgot-password/', ForgotPasswordView.as_view(), name='auth-forgot-password'),
    path('reset-password/',  ResetPasswordView.as_view(),  name='auth-reset-password'),

    # API key management
    path('api-key/', ApiKeyView.as_view(), name='auth-api-key'),
]
