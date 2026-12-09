"""
Production — Render (web) + Supabase (PostgreSQL) + Cloudflare R2 + Netlify (frontend)

Redis isteğe bağlı:
  - Varsa: Celery + cache tam çalışır
  - Yoksa: Celery çalışmaz, scheduled task'lar /api/v1/cron/ endpoint'i
           üzerinden cron-job.org veya GitHub Actions ile tetiklenir.
           Cache için locmem kullanılır (her restart'ta sıfırlanır).
"""
from .base import *

DEBUG = False

ALLOWED_HOSTS = [h.strip() for h in config('ALLOWED_HOSTS', default='').split(',') if h.strip()]

# Safety net: Render always injects the service's own hostname as
# RENDER_EXTERNAL_HOSTNAME. Auto-allow it so the backend never 400s with
# DisallowedHost when the service URL changes (e.g. after a service rename).
_RENDER_HOST = config('RENDER_EXTERNAL_HOSTNAME', default='')
if _RENDER_HOST and _RENDER_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_RENDER_HOST)

# Render, Netlify'ın proxy'si üzerinden gelir — origin header'ı güven
CSRF_TRUSTED_ORIGINS = [o.strip() for o in config('CSRF_TRUSTED_ORIGINS', default='').split(',') if o.strip()]
# Auto-trust the Render host for CSRF (admin login POST) too.
if _RENDER_HOST:
    _render_origin = f'https://{_RENDER_HOST}'
    if _render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_render_origin)

# ── Database: Supabase (PostgreSQL) ───────────────────────────────────────────
# Supabase → Project Settings → Database → Connection string (URI)
# Transaction Mode pooler kullan (port 6543) — Render ephemeral connections için
# DB_URL=postgresql://postgres.[PROJECT]:[PASS]@aws-0-[REGION].pooler.supabase.com:6543/postgres
#
# Bağlantılar istekler arasında yeniden kullanılır (DB_CONN_MAX_AGE, varsayılan 300 sn).
# Her istekte sıfırdan TLS + auth el sıkışması uzak bölgedeki Supabase'e ~4-5 gidiş-dönüş
# demekti (istek başına ~1 sn). Transaction pooler (6543) ile de güvenli: psycopg2 prepared
# statement kullanmaz, server-side cursor'lar kapalı (DISABLE_SERVER_SIDE_CURSORS), ve
# CONN_HEALTH_CHECKS kopmuş bağlantıyı istek başında yeniler. 0 = eski davranış.
_DB_CONN_MAX_AGE = config('DB_CONN_MAX_AGE', default=300, cast=int)
_DB_URL = config('DATABASE_URL', default='')
if _DB_URL:
    import dj_database_url
    DATABASES = {
        'default': dj_database_url.parse(
            _DB_URL,
            conn_max_age=_DB_CONN_MAX_AGE,
            conn_health_checks=True,
            ssl_require=True,
        )
    }
    DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = True
else:
    # Ayrı env var'larla da ayarlanabilir
    DATABASES = {
        'default': {
            'ENGINE':   'django.db.backends.postgresql',
            'NAME':     config('DB_NAME'),
            'USER':     config('DB_USER'),
            'PASSWORD': config('DB_PASSWORD'),
            'HOST':     config('DB_HOST'),
            'PORT':     config('DB_PORT', default='5432'),
            'OPTIONS':  {'connect_timeout': 10, 'sslmode': 'require'},
            'CONN_MAX_AGE': _DB_CONN_MAX_AGE,
            'CONN_HEALTH_CHECKS': True,
            'DISABLE_SERVER_SIDE_CURSORS': True,
        }
    }

# ── Cache & Celery: Redis isteğe bağlı ───────────────────────────────────────
_REDIS_URL = config('REDIS_URL', default='')

if _REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND':  'django_redis.cache.RedisCache',
            'LOCATION': _REDIS_URL,
            'OPTIONS':  {'CLIENT_CLASS': 'django_redis.client.DefaultClient'},
        }
    }
    CELERY_BROKER_URL     = _REDIS_URL
    CELERY_RESULT_BACKEND = _REDIS_URL
else:
    # Redis yoksa → locmem (restart'ta sıfırlanır ama tüm sync özellikler çalışır)
    # Scheduled task'lar /api/v1/cron/ üzerinden tetiklenmeli
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        }
    }
    CELERY_BROKER_URL     = 'memory://'
    CELERY_RESULT_BACKEND = 'cache+memory://'

CELERY_ACCEPT_CONTENT    = ['json']
CELERY_TASK_SERIALIZER   = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE          = 'UTC'

# ── Storage: Cloudflare R2 ────────────────────────────────────────────────────
DEFAULT_FILE_STORAGE    = 'apps.core.storage.r2.R2Storage'
AWS_ACCESS_KEY_ID       = config('R2_ACCESS_KEY_ID',       default='')
AWS_SECRET_ACCESS_KEY   = config('R2_SECRET_ACCESS_KEY',   default='')
AWS_STORAGE_BUCKET_NAME = config('R2_BUCKET_NAME',         default='')
AWS_S3_ENDPOINT_URL     = config('R2_ENDPOINT_URL',        default='')
AWS_S3_REGION_NAME      = 'auto'
AWS_DEFAULT_ACL         = None
AWS_S3_FILE_OVERWRITE   = False
AWS_QUERYSTRING_AUTH    = True
AWS_S3_SIGNATURE_VERSION = 's3v4'

# ── Middleware (WhiteNoise inject — insert() unreliable, explicit list) ───────
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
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

# ── Static files: WhiteNoise ──────────────────────────────────────────────────
STATICFILES_STORAGE = 'whitenoise.storage.CompressedStaticFilesStorage'
STATIC_URL  = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

# ── Email: Resend HTTP API (avoids SMTP port blocks on Render free tier) ──────
EMAIL_BACKEND  = 'apps.core.email_backend.ResendEmailBackend'
RESEND_API_KEY = config('RESEND_API_KEY', default='')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='Filesterr <noreply@filesterr.com>')

# ── Paddle Billing ────────────────────────────────────────────────────────────
PADDLE_WEBHOOK_SECRET = config('PADDLE_WEBHOOK_SECRET', default='')
PADDLE_API_KEY        = config('PADDLE_API_KEY', default='')

# ── Security ──────────────────────────────────────────────────────────────────
SECURE_SSL_REDIRECT            = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
SESSION_COOKIE_SECURE          = True
CSRF_COOKIE_SECURE             = True
SECURE_HSTS_SECONDS            = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD            = True
SECURE_PROXY_SSL_HEADER        = ('HTTP_X_FORWARDED_PROTO', 'https')

# ── Logging: always write errors to stderr (visible in Render logs) ───────────
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[%(levelname)s %(asctime)s %(module)s] %(message)s',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'WARNING',
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.security': {
            'handlers': ['console'],
            'level': 'ERROR',
            'propagate': False,
        },
    },
}

# ── Sentry ────────────────────────────────────────────────────────────────────
_SENTRY_DSN = config('SENTRY_DSN', default='')
if _SENTRY_DSN:
    import sentry_sdk
    sentry_sdk.init(
        dsn=_SENTRY_DSN,
        environment=config('SENTRY_ENV', default='production'),
        send_default_pii=True,          # attach request headers + user (email/IP) to errors
        enable_logs=True,               # forward Python logging → Sentry Logs
        traces_sample_rate=0.2,         # 20% perf tracing — 1.0 would burn the quota
        profile_session_sample_rate=0.1,
        profile_lifecycle='trace',      # profile only during sampled transactions
    )
