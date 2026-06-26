"""
Visitor Identity Service

Identity resolution priority (strongest → weakest):
  1. JWT token        → exact user
  2. Cookie (fstr_vid) → browser-level UUID
  3. Fingerprint hash  → passive HTTP-header FP
  4. IP address        → weakest, short TTL

DB record created on first contact and updated on each subsequent visit.
Cache is used as a fast-path in front of DB to avoid per-request queries.
"""
import uuid
from dataclasses import dataclass, field

from django.conf import settings
from django.core.cache import cache

_COOKIE     = settings.VISITOR_COOKIE_NAME
_COOKIE_TTL = settings.VISITOR_COOKIE_MAX_AGE
_ANON_QUOTA = settings.ABUSE['anon_upload_daily']

_FP_CACHE_TTL  = 3600
_IP_CACHE_TTL  = 600
_BLK_CACHE_TTL = 86400


@dataclass
class VisitorProfile:
    visitor_id:       str
    is_authenticated: bool = False
    user_id:          str | None = None

    cookie_id:   str | None = None
    fingerprint: str | None = None
    ip:          str | None = None

    seen_before:       bool = False
    anon_uploads_used: int  = 0
    anon_quota_left:   int  = field(init=False)
    is_blocked:        bool = False

    fp_db_id: str | None = None

    def __post_init__(self):
        self.anon_quota_left = max(0, _ANON_QUOTA - self.anon_uploads_used)

    @property
    def can_upload_anonymously(self) -> bool:
        return not self.is_blocked and self.anon_quota_left > 0

    def to_response_dict(self) -> dict:
        return {
            'visitor_id':             self.visitor_id,
            'seen_before':            self.seen_before,
            'is_authenticated':       self.is_authenticated,
            'anon_uploads_used':      self.anon_uploads_used,
            'anon_quota_left':        self.anon_quota_left,
            'can_upload_anonymously': self.can_upload_anonymously,
        }


class VisitorService:

    # ── public API ──────────────────────────────────────────────────────────

    def identify(self, request) -> VisitorProfile:
        if request.user and request.user.is_authenticated:
            return VisitorProfile(
                visitor_id=str(request.user.pk),
                is_authenticated=True,
                user_id=str(request.user.pk),
                seen_before=True,
            )

        visitor_id = self._resolve_visitor_id(request)
        profile    = self._load_profile(visitor_id, request)
        return profile

    def consume_anon_upload(self, visitor_id: str) -> bool:
        key   = self._upload_key(visitor_id)
        count = cache.get_or_set(key, 0, timeout=86400)
        if count >= _ANON_QUOTA:
            return False
        cache.incr(key)
        return True

    def mark_seen(self, visitor_id: str, request):
        cache.set(self._seen_key(visitor_id), True, timeout=_COOKIE_TTL)

        fp_hash = getattr(request, 'fingerprint', None)
        ip      = getattr(request, 'client_ip', None)
        ua_obj  = getattr(request, 'user_agent', None)

        if fp_hash:
            cache.set(self._fp_key(fp_hash), visitor_id, timeout=_FP_CACHE_TTL)
            self._upsert_fingerprint(fp_hash, visitor_id, ip, ua_obj, request)

        if ip:
            cache.set(self._ip_key(ip), visitor_id, timeout=_IP_CACHE_TTL)

    def link_user(self, visitor_id: str, user) -> int:
        """Link all DeviceFingerprint records for this visitor_id to a user account."""
        from apps.core.models import DeviceFingerprint
        return DeviceFingerprint.objects.filter(
            visitor_id=visitor_id,
            user__isnull=True,
        ).update(user=user)

    def set_cookie(self, response, visitor_id: str):
        response.set_cookie(
            _COOKIE,
            visitor_id,
            max_age=_COOKIE_TTL,
            httponly=True,
            samesite='Lax',
            secure=not settings.DEBUG,
        )

    # ── private ─────────────────────────────────────────────────────────────

    def _resolve_visitor_id(self, request) -> str:
        cookie_id = request.COOKIES.get(_COOKIE)
        if cookie_id and self._is_valid_uuid(cookie_id):
            return cookie_id

        fp = getattr(request, 'fingerprint', None)
        if fp:
            cached = cache.get(self._fp_key(fp))
            if cached:
                return cached
            db_vid = self._visitor_id_from_fp_db(fp)
            if db_vid:
                cache.set(self._fp_key(fp), db_vid, timeout=_FP_CACHE_TTL)
                return db_vid

        ip = getattr(request, 'client_ip', None)
        if ip:
            cached = cache.get(self._ip_key(ip))
            if cached:
                return cached

        return str(uuid.uuid4())

    def _load_profile(self, visitor_id: str, request) -> VisitorProfile:
        seen         = bool(cache.get(self._seen_key(visitor_id)))
        uploads_used = cache.get(self._upload_key(visitor_id)) or 0
        is_blocked   = bool(cache.get(self._block_key(visitor_id)))

        if not is_blocked:
            fp_hash = getattr(request, 'fingerprint', None)
            if fp_hash:
                is_blocked = self._is_blocked_in_db(fp_hash)
                if is_blocked:
                    cache.set(self._block_key(visitor_id), True, timeout=_BLK_CACHE_TTL)

        return VisitorProfile(
            visitor_id=visitor_id,
            cookie_id=request.COOKIES.get(_COOKIE),
            fingerprint=getattr(request, 'fingerprint', None),
            ip=getattr(request, 'client_ip', None),
            seen_before=seen,
            anon_uploads_used=int(uploads_used),
            is_blocked=is_blocked,
        )

    @staticmethod
    def _upsert_fingerprint(fp_hash, visitor_id, ip, ua_obj, request):
        """Persist fingerprint to DB. Wrapped in try/except — analytics must never block uploads."""
        try:
            from apps.core.models import DeviceFingerprint
            ua_raw  = request.META.get('HTTP_USER_AGENT', '') if request else ''
            is_bot  = bool(ua_obj and ua_obj.is_bot)
            browser = str(ua_obj.browser.family) if ua_obj else None
            os_name = str(ua_obj.os.family) if ua_obj else None
            if is_bot:
                device = 'bot'
            elif ua_obj and ua_obj.is_mobile:
                device = 'mobile'
            elif ua_obj and ua_obj.is_tablet:
                device = 'tablet'
            elif ua_obj and ua_obj.is_pc:
                device = 'desktop'
            else:
                device = 'unknown'

            DeviceFingerprint.objects.update_or_create(
                fp_hash=fp_hash,
                defaults={
                    'visitor_id': visitor_id,
                    'ip_address': ip or None,
                    'user_agent': ua_raw[:2000] or None,
                    'ua_browser': browser,
                    'ua_os':      os_name,
                    'ua_device':  device,
                    'is_bot':     is_bot,
                },
            )
        except Exception:
            pass

    @staticmethod
    def _visitor_id_from_fp_db(fp_hash: str) -> str | None:
        try:
            from apps.core.models import DeviceFingerprint
            result = DeviceFingerprint.objects.filter(fp_hash=fp_hash).values_list('visitor_id', flat=True).first()
            return str(result) if result else None
        except Exception:
            return None

    @staticmethod
    def _is_blocked_in_db(fp_hash: str) -> bool:
        try:
            from apps.core.models import DeviceFingerprint
            return DeviceFingerprint.objects.filter(fp_hash=fp_hash, is_blocked=True).exists()
        except Exception:
            return False

    @staticmethod
    def _seen_key(vid):    return f'visitor:seen:{vid}'

    @staticmethod
    def _upload_key(vid):  return f'visitor:anon_uploads:{vid}'

    @staticmethod
    def _block_key(vid):   return f'visitor:blocked:{vid}'

    @staticmethod
    def _fp_key(fp):       return f'visitor:fp:{fp}'

    @staticmethod
    def _ip_key(ip):       return f'visitor:ip:{ip}'

    @staticmethod
    def _is_valid_uuid(value: str) -> bool:
        try:
            uuid.UUID(value)
            return True
        except ValueError:
            return False


visitor_service = VisitorService()
