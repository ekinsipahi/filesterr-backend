from rest_framework import serializers
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

User = get_user_model()


class RegisterSerializer(serializers.ModelSerializer):
    password  = serializers.CharField(write_only=True, min_length=8, validators=[validate_password])
    password2 = serializers.CharField(write_only=True)

    class Meta:
        model  = User
        # SECURITY: never accept `plan` (or any billing field) from the client.
        # Plans are granted ONLY by verified payment webhooks / admin / grant_premium.
        # (A writable `plan` here let anyone register straight into promax.)
        fields = ('email', 'username', 'password', 'password2')

    def validate(self, attrs):
        if attrs['password'] != attrs.pop('password2'):
            raise serializers.ValidationError({'password': 'Passwords do not match.'})
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class LoginSerializer(TokenObtainPairSerializer):
    """Email doğrulanmamışsa login engellenir ve doğrulama emaili yeniden gönderilir."""

    def validate(self, attrs):
        data = super().validate(attrs)

        if not self.user.is_email_verified:
            try:
                from apps.users.services import EmailVerificationService
                EmailVerificationService.send_verification_email(self.user)
            except Exception:
                pass
            raise serializers.ValidationError({
                'code':    'email_not_verified',
                'message': 'Please verify your email. We just resent the verification link to your inbox.',
            })

        return data


class UserSerializer(serializers.ModelSerializer):
    plan_config            = serializers.SerializerMethodField()
    has_paddle_subscription = serializers.SerializerMethodField()
    billing_period          = serializers.SerializerMethodField()

    class Meta:
        model  = User
        fields = (
            'id', 'email', 'username', 'plan', 'provider',
            'avatar_url', 'is_email_verified', 'plan_config', 'created_at',
            'api_key', 'plan_expires_at', 'payment_method',
            'has_paddle_subscription', 'billing_period',
        )
        # SECURITY: `plan` and `email` MUST stay read-only — PATCH /auth/me/ with
        # {"plan": "promax"} used to self-grant a paid plan with no expiry, and a
        # writable email skipped re-verification. Only username/avatar_url are editable.
        read_only_fields = ('id', 'email', 'plan', 'created_at', 'plan_config', 'provider', 'is_email_verified', 'api_key', 'plan_expires_at', 'payment_method', 'has_paddle_subscription', 'billing_period')

    def get_has_paddle_subscription(self, obj):
        from apps.payments.models import Payment
        return Payment.objects.filter(
            user=obj,
            provider='paddle',
            status=Payment.Status.FINISHED,
            provider_pay_id__startswith='sub_',
        ).exists()

    def get_billing_period(self, obj):
        """Latest paid period (monthly/annual) — used to pre-select the
        'Extend with crypto' checkout to the same cycle the user bought."""
        from apps.payments.models import Payment
        p = (
            Payment.objects
            .filter(user=obj, status=Payment.Status.FINISHED)
            .order_by('-created_at')
            .values_list('billing_period', flat=True)
            .first()
        )
        return p or 'monthly'

    def get_plan_config(self, obj):
        cfg = obj.plan_config.copy()
        cfg['storage_limit_gb']   = round(cfg['storage_limit']   / 1024**3, 1)
        cfg['file_size_limit_gb'] = round(cfg['file_size_limit'] / 1024**3, 1)
        cfg.pop('storage_limit')
        cfg.pop('file_size_limit')
        return cfg


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    token    = serializers.CharField()
    password = serializers.CharField(min_length=8, validators=[validate_password])


class OAuthCallbackSerializer(serializers.Serializer):
    code  = serializers.CharField()
    state = serializers.CharField(required=False, default='')


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField()
