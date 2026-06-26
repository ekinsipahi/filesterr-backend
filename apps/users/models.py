import uuid
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager
from django.db import models
from django.conf import settings


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError('Email required.')
        email = self.normalize_email(email)
        user  = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_oauth_user(self, email, provider, provider_id, **extra):
        """OAuth ile ilk kez gelen kullanıcı — şifresiz."""
        email = self.normalize_email(email)
        user  = self.model(
            email=email,
            provider=provider,
            provider_id=provider_id,
            is_email_verified=True,   # OAuth = email zaten doğrulanmış
            **extra,
        )
        user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault('is_staff', True)
        extra.setdefault('is_superuser', True)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):

    class Plan(models.TextChoices):
        ANONYMOUS = 'anonymous', 'Anonymous'
        FREE      = 'free',      'Free'
        PREMIUM   = 'premium',   'Premium'
        PRO       = 'pro',       'Pro'
        PRO_MAX   = 'promax',    'Pro Max'

    class Provider(models.TextChoices):
        EMAIL  = 'email',  'Email'
        GOOGLE = 'google', 'Google'
        GITHUB = 'github', 'GitHub'

    id       = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email    = models.EmailField(unique=True)
    username = models.CharField(max_length=40, unique=True, blank=True, null=True)
    plan     = models.CharField(max_length=16, choices=Plan.choices, default=Plan.FREE)

    # ── OAuth ─────────────────────────────────────────────────────────────────
    provider    = models.CharField(
        max_length=16,
        choices=Provider.choices,
        default=Provider.EMAIL,
    )
    provider_id = models.CharField(max_length=256, blank=True, null=True)  # Google/GitHub user id
    avatar_url  = models.URLField(blank=True, null=True)

    # ── Subscription ─────────────────────────────────────────────────────────
    class PaymentMethod(models.TextChoices):
        STRIPE = 'stripe', 'Stripe'
        CRYPTO = 'crypto', 'Crypto'

    plan_expires_at  = models.DateTimeField(null=True, blank=True)
    payment_method   = models.CharField(
        max_length=16,
        choices=PaymentMethod.choices,
        null=True, blank=True,
    )

    # ── API key ───────────────────────────────────────────────────────────────
    api_key = models.CharField(max_length=72, unique=True, null=True, blank=True)

    # ── Email verification ────────────────────────────────────────────────────
    is_email_verified = models.BooleanField(default=False)

    is_active  = models.BooleanField(default=True)
    is_staff   = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD  = 'email'
    REQUIRED_FIELDS = []

    class Meta:
        db_table = 'users'
        ordering = ['-created_at']
        indexes  = [
            models.Index(fields=['provider', 'provider_id']),
        ]

    def __str__(self):
        return self.email

    # ── Plan helpers ──────────────────────────────────────────────────────────

    @property
    def plan_config(self) -> dict:
        return settings.PLAN_CONFIG[self.plan]

    @property
    def storage_limit(self) -> int:
        return self.plan_config['storage_limit']

    @property
    def file_size_limit(self) -> int:
        return self.plan_config['file_size_limit']

    @property
    def has_ads(self) -> bool:
        return self.plan_config['ads']

    @property
    def can_use_direct_links(self) -> bool:
        return self.plan_config['direct_links']

    @property
    def can_password_protect(self) -> bool:
        return self.plan_config['password_protect']

    @property
    def analytics_level(self) -> str:
        return self.plan_config['analytics']


class UserToken(models.Model):
    class TokenType(models.TextChoices):
        EMAIL_VERIFY   = 'email_verify',   'Email Verify'
        PASSWORD_RESET = 'password_reset', 'Password Reset'

    user       = models.ForeignKey(User, on_delete=models.CASCADE, related_name='tokens')
    token      = models.CharField(max_length=128, unique=True)
    token_type = models.CharField(max_length=20, choices=TokenType.choices)
    expires_at = models.DateTimeField()
    used       = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'user_tokens'
        indexes  = [models.Index(fields=['token', 'token_type'])]
