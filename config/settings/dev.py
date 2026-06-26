"""
Geliştirme ortamı.
- SQLite3 (kurulum gerektirmez)
- Yerel dosya depolama (media/ klasörü)
- Email → console'a yazar
- Redis gereksizse dummy cache kullanabilirsin
"""
from .base import *

DEBUG         = True
ALLOWED_HOSTS = ['*']

# ── Database: SQLite3 ─────────────────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

# ── Cache: Redis varsa kullan, yoksa locmem ───────────────────────────────────
_REDIS_URL = config('REDIS_URL', default='')

if _REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': _REDIS_URL,
            'OPTIONS': {'CLIENT_CLASS': 'django_redis.client.DefaultClient'},
        }
    }
    CELERY_BROKER_URL     = _REDIS_URL
    CELERY_RESULT_BACKEND = _REDIS_URL
else:
    # Redis kurulu değilse locmem — Celery çalışmaz ama API çalışır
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

# ── Storage: R2 varsa kullan, yoksa yerel ────────────────────────────────────
_R2_KEY = config('R2_ACCESS_KEY_ID', default='')

if _R2_KEY:
    DEFAULT_FILE_STORAGE    = 'apps.core.storage.r2.R2Storage'
    AWS_ACCESS_KEY_ID       = config('R2_ACCESS_KEY_ID')
    AWS_SECRET_ACCESS_KEY   = config('R2_SECRET_ACCESS_KEY')
    AWS_STORAGE_BUCKET_NAME = config('R2_BUCKET_NAME')
    AWS_S3_ENDPOINT_URL     = config('R2_ENDPOINT_URL')
    AWS_S3_REGION_NAME      = 'auto'
    AWS_DEFAULT_ACL         = None
    AWS_S3_FILE_OVERWRITE   = False
    AWS_QUERYSTRING_AUTH    = True
    AWS_S3_SIGNATURE_VERSION = 's3v4'
else:
    MEDIA_URL  = '/media/'
    MEDIA_ROOT = BASE_DIR / 'media'
    DEFAULT_FILE_STORAGE = 'django.core.files.storage.FileSystemStorage'

# ── Email: terminale yaz ─────────────────────────────────────────────────────
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# ── DRF browsable API aktif ──────────────────────────────────────────────────
REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'] += [
    'rest_framework.renderers.BrowsableAPIRenderer',
]

# ── Debug toolbar ─────────────────────────────────────────────────────────────
try:
    import debug_toolbar
    INSTALLED_APPS  += ['debug_toolbar']
    MIDDLEWARE      += ['debug_toolbar.middleware.DebugToolbarMiddleware']
    INTERNAL_IPS     = ['127.0.0.1']
except ImportError:
    pass
