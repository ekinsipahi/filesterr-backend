from datetime import timedelta
from pathlib import Path
from decouple import config

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = config('SECRET_KEY')
DEBUG      = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='').split(',')

DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'django_filters',
    'storages',
]

LOCAL_APPS = [
    'apps.core',
    'apps.users',
    'apps.files',
    'apps.analytics',
    'apps.ads',
    'apps.payments',
    'apps.support',
    'apps.promoted',
    'apps.payouts',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'apps.core.middleware.request_context.RequestContextMiddleware',
    'apps.core.middleware.fingerprint.FingerprintMiddleware',
    'apps.core.middleware.abuse.AbusePreventionMiddleware',
]

ROOT_URLCONF      = 'config.urls'
WSGI_APPLICATION  = 'config.wsgi.application'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [],
    'APP_DIRS': True,
    'OPTIONS': {
        'context_processors': [
            'django.template.context_processors.debug',
            'django.template.context_processors.request',
            'django.contrib.auth.context_processors.auth',
            'django.contrib.messages.context_processors.messages',
        ],
    },
}]

# ── Auth ──────────────────────────────────────────────────────────────────────
AUTH_USER_MODEL = 'users.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ── JWT ───────────────────────────────────────────────────────────────────────
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME':    timedelta(minutes=60),
    'REFRESH_TOKEN_LIFETIME':   timedelta(days=30),
    'ROTATE_REFRESH_TOKENS':    True,
    'BLACKLIST_AFTER_ROTATION': True,
    'AUTH_HEADER_TYPES':        ('Bearer',),
}

# ── CORS ──────────────────────────────────────────────────────────────────────
CORS_ALLOWED_ORIGINS   = config('CORS_ALLOWED_ORIGINS', default='http://localhost:3000').split(',')
CORS_ALLOW_CREDENTIALS = True
# Allow Sentry distributed-tracing headers so the browser SDK can link
# frontend traces to backend transactions without tripping CORS preflight.
from corsheaders.defaults import default_headers as _cors_default_headers
CORS_ALLOW_HEADERS = (*_cors_default_headers, 'sentry-trace', 'baggage')

# ── DRF ───────────────────────────────────────────────────────────────────────
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'apps.users.authentication.ExpiryAwareJWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticatedOrReadOnly',
    ),
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ),
    'DEFAULT_PAGINATION_CLASS': 'apps.core.pagination.StandardPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_THROTTLE_CLASSES': [
        'apps.core.throttling.AnonRateThrottle',
        'apps.core.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon':          '60/minute',
        'user':          '300/minute',
        'anon_upload':   '10/day',
        'user_upload':   '200/day',
        'anon_download': '50/day',
    },
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
    'EXCEPTION_HANDLER': 'apps.core.exceptions.custom_exception_handler',
}

# ── Internationalisation ──────────────────────────────────────────────────────
LANGUAGE_CODE = 'en-us'
TIME_ZONE     = 'UTC'
USE_I18N      = True
USE_TZ        = True

# ── Static ────────────────────────────────────────────────────────────────────
STATIC_URL        = '/static/'
STATIC_ROOT       = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ── Upload ────────────────────────────────────────────────────────────────────
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024   # 10 MB → sonrası diske
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
CHUNK_SIZE                  = 5  * 1024 * 1024   # 5 MB per chunk
UPLOAD_TOKEN_TTL            = 300                 # saniye

# ── Plan limits ───────────────────────────────────────────────────────────────
GB = 1024 ** 3
TB = 1024 ** 4
MB = 1024 ** 2

# When a paid plan lapses the user drops to 'free', but their previously
# "kept-forever" files aren't nuked on the next cleanup run — they get a grace
# window (below) before deletion, plus win-back emails to reactivate.
PLAN_GRACE_DAYS     = config('PLAN_GRACE_DAYS', default=30, cast=int)
# Days AFTER downgrade to send the soft-sell win-back email (the final "deleted
# tomorrow" email is driven by the file's own expires_at, ~1 day before).
WINBACK_SOFTSELL_DAY = config('WINBACK_SOFTSELL_DAY', default=14, cast=int)

PLAN_CONFIG = {
    # Free tiers (owner 2026-12-09): a file lives while it gets traffic. retention_days is an INACTIVITY window:
    # every real download restarts it (apps/files/api/views._extend_retention). Premium+ files never expire.
    'anonymous': {
        'storage_limit':   512 * MB,
        'file_size_limit': 500 * MB,
        'retention_days':  7,
        'ads':             True,
        'direct_links':    False,
        'password_protect': False,
        'expiry_links':    True,
        'analytics':       'basic',
    },
    'free': {
        'storage_limit':   10  * GB,
        'file_size_limit': 1   * GB,
        'retention_days':  30,
        'ads':             True,
        'direct_links':    True,
        'password_protect': False,
        'expiry_links':    True,
        'analytics':       'basic',
    },
    'premium': {
        'storage_limit':   100 * GB,
        'file_size_limit': 5   * GB,
        'retention_days':  None,
        'ads':             True,    # paid: switchable per file (File.gate_off)
        'direct_links':    True,
        'password_protect': True,
        'expiry_links':    True,
        'analytics':       'advanced',
    },
    'pro': {
        'storage_limit':   500 * GB,
        'file_size_limit': 20  * GB,
        'retention_days':  None,
        'ads':             True,    # paid: switchable per file (File.gate_off)
        'direct_links':    True,
        'password_protect': True,
        'expiry_links':    True,
        'analytics':       'full',
    },
    'promax': {
        'storage_limit':   2 * TB,
        'file_size_limit': 50 * GB,
        'retention_days':  None,
        'ads':             True,    # paid: switchable per file (File.gate_off)
        'direct_links':    True,
        'password_protect': True,
        'expiry_links':    True,
        'analytics':       'full',
    },
}

# ── MediaFire multi-account storage ──────────────────────────────────────────
# Used for anonymous/free plan uploads to keep abuse risk off R2.
# Each account entry: {"email":"...","password":"...","app_id":"...","api_key":"...","storage_limit_gb":10}
# app_id/api_key are per-account (separate MediaFire Developer app registrations).
import json as _json
MEDIAFIRE_ACCOUNTS = _json.loads(config('MEDIAFIRE_ACCOUNTS', default='[]'))

# ── IPInfo (datacenter / ASN lookup) ─────────────────────────────────────────
IPINFO_TOKEN = config('IPINFO_TOKEN', default='')

# ── Cloudflare Turnstile CAPTCHA ──────────────────────────────────────────────
# Gerçek key almak için: https://dash.cloudflare.com → Turnstile → Add site
# Test keys (her ortamda çalışır, production'da değiştir):
TURNSTILE_SECRET_KEY = config('TURNSTILE_SECRET_KEY', default='1x0000000000000000000000000000000AA')
TURNSTILE_SITE_KEY   = config('TURNSTILE_SITE_KEY',   default='1x00000000000000000000AA')

# ── Abuse prevention ──────────────────────────────────────────────────────────
ABUSE = {
    'anon_upload_daily':    10,
    'ip_upload_daily':      15,
    'fingerprint_daily':    20,
    'suspicious_threshold': 50,
    'block_threshold':      80,
    'scores': {
        'datacenter_ip':    30,
        'bad_user_agent':   20,
        'tls_bot_signal':   25,
        'flood_speed':      15,
        'generic_fp':       10,
    },
    'blocked_ua_prefixes': [
        'curl', 'python-requests', 'python-urllib',
        'wget', 'scrapy', 'go-http-client',
        'libwww-perl', 'okhttp',
    ],
}

# ── Ads / Bandit ──────────────────────────────────────────────────────────────
AD_GEO_PRIORS = {
    'US': 1.8, 'GB': 1.6, 'DE': 1.5,
    'AU': 1.4, 'CA': 1.4, 'NL': 1.3,
    'FR': 1.2, 'SE': 1.2,
}
AD_REWARD_THRESHOLD = 0.5   # CPM >= $0.50 = success; most banner/push CPMs are $0.3-2.0
AD_DECAY_FACTOR     = 0.95

# ── OAuth ─────────────────────────────────────────────────────────────────────
GOOGLE_CLIENT_ID     = config('GOOGLE_CLIENT_ID',     default='')
GOOGLE_CLIENT_SECRET = config('GOOGLE_CLIENT_SECRET', default='')
GOOGLE_REDIRECT_URI  = config('GOOGLE_REDIRECT_URI',  default='http://localhost:3000/auth/google/callback')

GITHUB_CLIENT_ID     = config('GITHUB_CLIENT_ID',     default='')
GITHUB_CLIENT_SECRET = config('GITHUB_CLIENT_SECRET', default='')
GITHUB_REDIRECT_URI  = config('GITHUB_REDIRECT_URI',  default='http://localhost:3000/auth/github/callback')

# ── Email ─────────────────────────────────────────────────────────────────────
EMAIL_BACKEND       = config('EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend')
EMAIL_HOST          = config('EMAIL_HOST',    default='smtp.gmail.com')
EMAIL_PORT          = config('EMAIL_PORT',    default=587, cast=int)
EMAIL_USE_TLS       = True
EMAIL_HOST_USER     = config('EMAIL_HOST_USER',     default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL  = config('DEFAULT_FROM_EMAIL',  default='noreply@filesterr.com')
FRONTEND_URL        = config('FRONTEND_URL', default='http://localhost:3000')

# Where new support-ticket notifications are sent
SUPPORT_NOTIFY_EMAIL = config('SUPPORT_NOTIFY_EMAIL', default='ekinsipahi8@gmail.com')
# Backend host that serves /admin (used for clickable links in notification emails)
ADMIN_BASE_URL = config('ADMIN_BASE_URL', default='https://filesterr-backend-a0ny.onrender.com')

# ── Password reset ────────────────────────────────────────────────────────────
PASSWORD_RESET_TTL = 3600   # 1 saat

# ── Visitor identity ─────────────────────────────────────────────────────────
VISITOR_COOKIE_NAME    = 'fstr_vid'
VISITOR_COOKIE_MAX_AGE = 365 * 24 * 3600

# ── Cron endpoint (Redis/Celery olmayan ortamlar için) ────────────────────────
# POST /api/v1/cron/ Authorization: Bearer <CRON_SECRET>
# Dış servis: cron-job.org veya GitHub Actions
CRON_SECRET = config('CRON_SECRET', default='')

# ── NOWPayments (crypto checkout) ─────────────────────────────────────────────
NOWPAYMENTS_API_KEY    = config('NOWPAYMENTS_API_KEY',    default='')
NOWPAYMENTS_IPN_SECRET = config('NOWPAYMENTS_IPN_SECRET', default='')
NOWPAYMENTS_PUBLIC_KEY = config('NOWPAYMENTS_PUBLIC_KEY', default='')
NOWPAYMENTS_SANDBOX    = config('NOWPAYMENTS_SANDBOX',    default=True, cast=bool)
SITE_URL               = config('SITE_URL', default='https://filesterr.com')

# ── Promoted follow gate (apps/promoted) ─────────────────────────────────────
# Download page of a non-premium uploader + after a free/anonymous upload: "follow this
# account or get Premium". No live campaign → nothing changes (the ad flow stays).
PROMOTED_GATE_ENABLED = config('PROMOTED_GATE_ENABLED', default=True, cast=bool)
PROMOTED_TURNSTILE    = config('PROMOTED_TURNSTILE',    default=True, cast=bool)
# Both Instagram and TikTok available → the visitor picks the platform first (like Linksterr /r/).
PROMOTED_PLATFORM_CHOICE = config('PROMOTED_PLATFORM_CHOICE', default=True, cast=bool)
# Linksterr partner API (campaign hub + attribution). Empty secret → sync off.
# Same value as PARTNER_SECRET_FILESTERR on Linksterr; backend-only, never in the frontend.
LINKSTERR_PARTNER_URL    = config('LINKSTERR_PARTNER_URL',    default='https://linksterr.com')
LINKSTERR_PARTNER_SECRET = config('LINKSTERR_PARTNER_SECRET', default='')
# Optional key for the pseudonymous owner/file/device/IP ids sent to Linksterr (uploader earnings).
# Empty → derived from SECRET_KEY (apps/promoted/linksterr._salt). Filesterr-only, never logged or sent.
FILESTERR_ID_SALT = config('FILESTERR_ID_SALT', default='')

# ── Ad Network Stats APIs ─────────────────────────────────────────────────────
AD_STATS_ADSTERRA_KEY          = config('ADSTERRA_API_KEY',          default='')
AD_STATS_HILLTOPADS_KEY        = config('HILLTOPADS_API_KEY',         default='')
AD_STATS_EXOCLICK_KEY          = config('EXOCLICK_API_KEY',           default='')
# Adcash: username+password auth → JWT (15 min). Publisher ID from dashboard URL.
AD_STATS_ADCASH_USERNAME       = config('ADCASH_USERNAME',           default='')
AD_STATS_ADCASH_PASSWORD       = config('ADCASH_PASSWORD',           default='')
AD_STATS_ADCASH_PUBLISHER_ID   = config('ADCASH_PUBLISHER_ID',       default='')
AD_STATS_MONETAG_KEY           = config('MONETAG_API_KEY',           default='')
AD_STATS_ADMAVEN_KEY           = config('ADMAVEN_API_KEY',           default='')

# ── Celery Beat Schedule ──────────────────────────────────────────────────────
from celery.schedules import crontab

CELERY_BEAT_SCHEDULE = {
    # Pull yesterday's CPM from all ad networks — every hour at :05
    'pull-ad-stats-hourly': {
        'task':     'apps.ads.tasks.pull_ad_stats',
        'schedule': crontab(minute=5),
    },
    # Soften old alpha/beta params so bandit adapts to trends — every day at 03:00 UTC
    'decay-bandit-params-daily': {
        'task':     'apps.ads.tasks.decay_bandit_params',
        'schedule': crontab(hour=3, minute=0),
    },
}
