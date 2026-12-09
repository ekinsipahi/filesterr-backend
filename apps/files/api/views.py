import logging
import mimetypes
import os
import urllib.error
import urllib.parse
import urllib.request
import json
import uuid
from datetime import timedelta

logger = logging.getLogger(__name__)

from django.conf import settings
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.authentication import OptionalJWTAuthentication
from apps.core.models import DeviceFingerprint
from apps.files.models import File, Folder
from apps.files.api.serializers import (
    FileUploadSerializer,
    FolderSerializer,
    FileDetailSerializer,
    FilePublicSerializer,
    FileListSerializer,
    ClaimFilesSerializer,
)


def _delete_from_storage(file_obj) -> None:
    from apps.files.services import delete_file_from_backend
    delete_file_from_backend(file_obj)


def _verify_turnstile(token: str, ip: str | None) -> bool:
    """Verify Cloudflare Turnstile CAPTCHA token. Returns True on success."""
    secret = settings.TURNSTILE_SECRET_KEY
    # Test secret key always passes
    if secret == '1x0000000000000000000000000000000AA':
        return bool(token)
    try:
        data = urllib.parse.urlencode({'secret': secret, 'response': token, **(({'remoteip': ip}) if ip else {})}).encode()
        with urllib.request.urlopen('https://challenges.cloudflare.com/turnstile/v0/siteverify', data, timeout=5) as r:
            return json.loads(r.read()).get('success', False)
    except Exception:
        return False


def _can_manage_file(request, file_obj) -> bool:
    """
    SECURITY (2026-12-09 IDOR fix): who may read/delete a file through the
    private endpoints.
      * owned file      → only its owner.
      * anonymous file  → only the device that uploaded it (fingerprint match),
                          whether or not that device is logged in now.
    Previously ANY logged-in user passed for anonymous files because the check
    was `if file_obj.owner_id and owner != user` (owner_id None → allowed).
    """
    user = getattr(request, 'user', None)
    if file_obj.owner_id:
        return bool(user and user.is_authenticated and str(file_obj.owner_id) == str(user.pk))
    fp_hash = getattr(request, 'fingerprint', None)
    return bool(fp_hash and file_obj.fingerprint_id and file_obj.fingerprint.fp_hash == fp_hash)


def _get_plan_config(request):
    """Return PLAN_CONFIG dict for the current request user."""
    if request.user and request.user.is_authenticated:
        plan = request.user.plan
    else:
        plan = 'anonymous'
    return settings.PLAN_CONFIG[plan], plan


def _get_storage_used(user=None, fingerprint=None) -> int:
    """Sum of sizes of all non-deleted files for this owner or fingerprint."""
    qs = File.objects.filter(status__in=(File.Status.READY, File.Status.UPLOADING, File.Status.CLAIMED))
    if user and user.is_authenticated:
        qs = qs.filter(owner=user)
    elif fingerprint:
        qs = qs.filter(fingerprint=fingerprint, owner__isnull=True)
    else:
        return 0

    from django.db.models import Sum
    result = qs.aggregate(total=Sum('size'))['total']
    return result or 0


def _uploader_device(request) -> str:
    """The follow-gate device cookie of the uploading browser ('' if absent or malformed)."""
    from apps.promoted.services import DEVICE_COOKIE, _DEVICE_RE
    raw = (request.COOKIES.get(DEVICE_COOKIE) or '').strip().lower()
    return raw if _DEVICE_RE.match(raw) else ''


def _get_or_create_fingerprint(request) -> DeviceFingerprint | None:
    """Resolve DeviceFingerprint from request. Returns None for authenticated users."""
    if request.user and request.user.is_authenticated:
        return None
    fp_hash = getattr(request, 'fingerprint', None)
    if not fp_hash:
        return None
    try:
        obj, _ = DeviceFingerprint.objects.get_or_create(
            fp_hash=fp_hash,
            defaults={
                'visitor_id': uuid.uuid4(),
                'ip_address': getattr(request, 'client_ip', None),
                'user_agent': request.META.get('HTTP_USER_AGENT', '')[:2000] or None,
            },
        )
        return obj
    except Exception:
        return None


class FileUploadView(APIView):
    """
    POST /api/v1/files/upload/

    Accepts multipart/form-data with `file` field.
    Authenticated users: checked against plan storage + per-file limits.
    Anonymous users: checked against anonymous plan limits + fingerprint abuse score.

    Never reads or executes the file — stores it as-is.
    """
    authentication_classes = [OptionalJWTAuthentication]
    parser_classes         = [MultiPartParser, FormParser]
    permission_classes     = [permissions.AllowAny]

    def post(self, request):
        # ── 0. CAPTCHA verification ──────────────────────────────────────────
        _is_auth = request.user and request.user.is_authenticated
        if not settings.DEBUG and not _is_auth:
            cf_token = request.data.get('cf_turnstile_response') or request.POST.get('cf_turnstile_response', '')
            if not cf_token:
                return Response(
                    {'error': {'code': 'captcha_required', 'message': 'CAPTCHA verification is required.'}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not _verify_turnstile(cf_token, getattr(request, 'client_ip', None)):
                return Response(
                    {'error': {'code': 'captcha_failed', 'message': 'CAPTCHA verification failed. Please try again.'}},
                    status=status.HTTP_400_BAD_REQUEST,
            )

        # ── 1. Blocked check ────────────────────────────────────────────────
        abuse_score = getattr(request, 'abuse_score', 0)
        if abuse_score >= settings.ABUSE['block_threshold']:
            return Response(
                {'error': {'code': 'blocked', 'message': 'Upload blocked.'}},
                status=status.HTTP_403_FORBIDDEN,
            )

        requires_captcha = getattr(request, 'requires_captcha', False)

        # ── 1b. R2 capacity check (free / anonymous only) ────────────────────
        _plan_slug_early = 'anonymous'
        if request.user and request.user.is_authenticated:
            _plan_slug_early = request.user.plan
        if _plan_slug_early in ('anonymous', 'free'):
            from apps.core.services.r2_capacity import is_upload_allowed
            if not is_upload_allowed():
                return Response(
                    {
                        'error': {
                            'code':    'capacity_limited',
                            'message': 'Upload capacity is currently limited.',
                        }
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        # ── 2. Validate input ───────────────────────────────────────────────
        serializer = FileUploadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {'error': {'code': 'bad_request', 'message': 'Invalid upload data.', 'detail': serializer.errors}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        uploaded = serializer.validated_data['file']
        expires_in_days = serializer.validated_data.get('expires_in', None)
        password_raw    = serializer.validated_data.get('password', '')
        is_one_time     = serializer.validated_data.get('is_one_time', False)
        folder_id       = serializer.validated_data.get('folder_id', None)

        plan_cfg, plan_slug = _get_plan_config(request)

        # ── 3. Per-file size check ───────────────────────────────────────────
        file_size_limit = plan_cfg['file_size_limit']
        if uploaded.size > file_size_limit:
            limit_mb = file_size_limit / (1024 * 1024)
            return Response(
                {
                    'error': {
                        'code':    'file_too_large',
                        'message': f'File exceeds {limit_mb:.0f} MB limit for your plan.',
                    }
                },
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        # ── 4. Storage quota check ───────────────────────────────────────────
        fingerprint = _get_or_create_fingerprint(request) if not (request.user and request.user.is_authenticated) else None
        used        = _get_storage_used(
            user=request.user if request.user and request.user.is_authenticated else None,
            fingerprint=fingerprint,
        )
        storage_limit = plan_cfg['storage_limit']
        if used + uploaded.size > storage_limit:
            return Response(
                {
                    'error': {
                        'code':    'storage_full',
                        'message': 'Not enough storage space. Delete old files or upgrade your plan.',
                    }
                },
                status=status.HTTP_507_INSUFFICIENT_STORAGE,
            )

        # ── 5. Detect MIME (server-side, never trust client) ────────────────
        name      = uploaded.name or 'file'
        mime_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'

        # ── 6. Build storage key / choose backend ────────────────────────────
        file_id = uuid.uuid4()
        ext     = os.path.splitext(name)[1].lower()
        if request.user and request.user.is_authenticated:
            folder = f'users/{request.user.pk}'
        else:
            folder = 'anon'
        from django.utils import timezone as tz
        now_str = tz.now().strftime('%Y/%m')

        # All users go to R2.
        storage_backend    = 'r2'
        mediafire_quickkey = None
        mediafire_account  = None

        # ── 7. Save to R2 ────────────────────────────────────────────────────
        storage_key = f'uploads/{folder}/{now_str}/{file_id}{ext}'
        uploaded.seek(0)
        saved_path = default_storage.save(storage_key, uploaded)

        # ── 8. Compute expiry ────────────────────────────────────────────────
        expires_at = None
        # A chosen expiry is a paid-plan option (the upload form offers it to Premium+ only). Free tiers run on the
        # inactivity window instead, which each download extends — so a chosen date there would not hold anyway.
        if expires_in_days and expires_in_days > 0 and plan_slug in _PAID_PLANS:
            expires_at = timezone.now() + timedelta(days=expires_in_days)
        elif plan_cfg.get('retention_days'):
            expires_at = timezone.now() + timedelta(days=plan_cfg['retention_days'])

        # ── 9. Resolve optional folder (premium+ only) ───────────────────────
        folder_obj = None
        if folder_id and request.user and request.user.is_authenticated:
            if plan_slug in ('premium', 'pro', 'promax'):
                try:
                    folder_obj = Folder.objects.get(pk=folder_id, owner=request.user)
                except Folder.DoesNotExist:
                    pass

        # ── 10. Hash password if provided (premium+ only) ────────────────────
        from django.contrib.auth.hashers import make_password as _hash
        password_hash   = None
        pw_protected    = False
        if password_raw and plan_slug in ('premium', 'pro', 'promax'):
            password_hash = _hash(password_raw)
            pw_protected  = True

        # ── 11. Create DB record ─────────────────────────────────────────────
        is_anon = not (request.user and request.user.is_authenticated)
        file_obj = File.objects.create(
            id=file_id,
            owner=request.user if not is_anon else None,
            fingerprint=fingerprint,
            folder=folder_obj,
            original_name=name,
            storage_key=saved_path,
            mime_type=mime_type,
            size=uploaded.size,
            status=File.Status.READY,
            is_anonymous=is_anon,
            expires_at=expires_at,
            is_one_time=bool(is_one_time and plan_slug in ('premium', 'pro', 'promax')),
            is_password_protected=pw_protected,
            password_hash=password_hash,
            storage_backend=storage_backend,
            mediafire_quickkey=mediafire_quickkey,
            mediafire_account=mediafire_account,
            uploader_device=_uploader_device(request),
        )

        # Track monthly Class A op for R2 budget accounting — only free/anon
        # uploads count toward the free-tier ceiling. Premium/comp (incl. admin)
        # uploads are excluded so they never inflate the counter or block free users.
        if plan_slug in ('anonymous', 'free'):
            from apps.core.services.r2_capacity import increment_upload_counter
            increment_upload_counter()

        return Response(
            FileDetailSerializer(file_obj, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class FileListView(APIView):
    """
    GET /api/v1/files/

    Returns files for the authenticated user.
    Anonymous users: returns files linked to their fingerprint (via visitor_id param).
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes     = [permissions.AllowAny]

    def get(self, request):
        if request.user and request.user.is_authenticated:
            files = File.objects.filter(
                owner=request.user,
                status__in=(File.Status.READY, File.Status.CLAIMED),
            ).order_by('-created_at')
        else:
            # Anonymous: resolve by fingerprint
            fp_hash = getattr(request, 'fingerprint', None)
            if not fp_hash:
                return Response({'results': [], 'count': 0})
            files = File.objects.filter(
                fingerprint__fp_hash=fp_hash,
                owner__isnull=True,
                status=File.Status.READY,
            ).order_by('-created_at')

        serializer = FileListSerializer(files, many=True, context={'request': request})
        data = serializer.data
        return Response({'results': data, 'count': len(data)})


class FileDetailView(APIView):
    """
    GET  /api/v1/files/{id}/  — detail
    DELETE /api/v1/files/{id}/  — soft delete
    """
    permission_classes = [permissions.AllowAny]

    def _get_file(self, request, file_id):
        """Retrieve file only if requester owns it."""
        try:
            file_obj = File.objects.get(pk=file_id)
        except (File.DoesNotExist, ValueError):
            return None, Response(
                {'error': {'code': 'not_found', 'message': 'File not found.'}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not _can_manage_file(request, file_obj):
            return None, Response(
                {'error': {'code': 'forbidden', 'message': 'Access denied.'}},
                status=status.HTTP_403_FORBIDDEN,
            )

        return file_obj, None

    def get(self, request, file_id):
        file_obj, err = self._get_file(request, file_id)
        if err:
            return err
        return Response(FileDetailSerializer(file_obj, context={'request': request}).data)

    def delete(self, request, file_id):
        file_obj, err = self._get_file(request, file_id)
        if err:
            return err

        _delete_from_storage(file_obj)
        file_obj.status = File.Status.DELETED
        file_obj.save(update_fields=['status', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class FilePublicInfoView(APIView):
    """
    GET /api/v1/files/public/{share_token}/

    Public download page info — no auth required.
    Runs bot/proxy detection and records a 'view' analytics event.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes     = [permissions.AllowAny]

    def get(self, request, share_token):
        try:
            file_obj = File.objects.get(share_token=share_token, status=File.Status.READY)
        except File.DoesNotExist:
            return Response(
                {'error': {'code': 'not_found', 'message': 'File not found or link expired.'}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if file_obj.is_expired:
            return Response(
                {'error': {'code': 'not_found', 'message': 'This link has expired.'}},
                status=status.HTTP_410_GONE,
            )

        # Run bot/proxy detection and update fingerprint
        fp = _get_or_create_fingerprint(request)
        if fp:
            from apps.core.services.bot_detection import bot_detection_service
            bot_detection_service.update_fingerprint(request, fp)

        _record_event(request, file_obj, 'view')

        # SECURITY: public serializer — no uploader email / internal id.
        return Response(FilePublicSerializer(file_obj, context={'request': request}).data)


class FileDownloadView(APIView):
    """
    GET /api/v1/files/public/{share_token}/download/

    Validates the request then issues a 60-second pre-signed R2 URL redirect.
    The client downloads directly from R2 — zero bandwidth through Django.
    Every call produces a unique signed URL so it cannot be shared or cached.
    Falls back to streaming in local dev (FileSystemStorage).
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes     = [permissions.AllowAny]

    def get(self, request, share_token):
        try:
            file_obj = File.objects.get(share_token=share_token, status=File.Status.READY)
        except File.DoesNotExist:
            raise Http404

        if file_obj.is_expired:
            raise Http404

        # Password check
        if file_obj.is_password_protected:
            from django.contrib.auth.hashers import check_password as _check
            pw = request.query_params.get('password', '')
            if not pw:
                return Response(
                    {'error': {'code': 'password_required', 'message': 'This file is password protected.'}},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
            if not _check(pw, file_obj.password_hash or ''):
                return Response(
                    {'error': {'code': 'wrong_password', 'message': 'Incorrect password.'}},
                    status=status.HTTP_403_FORBIDDEN,
                )

        # One-time: atomic UPDATE WHERE status=READY so only one concurrent request wins
        if file_obj.is_one_time:
            updated = File.objects.filter(pk=file_obj.pk, status=File.Status.READY).update(
                status=File.Status.DELETED
            )
            if not updated:
                raise Http404  # Another request already claimed this file

        # Download is recorded + counted only once a link is actually handed out
        # (see _count_download below) — not on wrong password / missing object.

        # ?redirect=1 → 302 straight to the file (a shareable "direct download"
        # link). Without it, return JSON {url} for the frontend's <a href> flow.
        # Direct links are a PREMIUM+ feature: for free/anon-owned files ignore
        # ?redirect=1 (the download still works via the normal JSON flow / page,
        # and analytics is recorded above either way).
        want_redirect = request.query_params.get('redirect') in ('1', 'true', 'yes')
        if want_redirect:
            _owner_plan = file_obj.owner.plan if file_obj.owner_id else 'anonymous'
            if _owner_plan not in ('premium', 'pro', 'promax'):
                want_redirect = False

        # ── MediaFire: get direct download URL from MediaFire API ────────────────
        if file_obj.storage_backend == 'mediafire':
            if not file_obj.mediafire_quickkey or not file_obj.mediafire_account_id:
                raise Http404
            from apps.core.storage.mediafire import get_download_link
            try:
                direct_url = get_download_link(file_obj.mediafire_account, file_obj.mediafire_quickkey)
            except Exception:
                raise Http404
            _count_download(request, file_obj)
            if want_redirect:
                return HttpResponseRedirect(direct_url)
            return Response({'url': direct_url}, status=status.HTTP_200_OK)

        # ── R2: verify the object exists then return a short-lived signed URL ────
        if not file_obj.storage_key or not default_storage.exists(file_obj.storage_key):
            raise Http404

        # Frontend uses <a href=url> for the actual download — avoids CORS issues
        # that would arise if fetch() tried to read a cross-origin R2 response.
        _count_download(request, file_obj)

        from apps.core.storage.r2 import R2Storage
        if isinstance(default_storage, R2Storage):
            signed_url = default_storage.generate_presigned_download_url(
                file_obj.storage_key,
                file_obj.original_name,
                expires=60,
            )
            if want_redirect:
                return HttpResponseRedirect(signed_url)
            return Response({'url': signed_url}, status=status.HTTP_200_OK)

        # ── Dev / local FileSystemStorage: stream directly ───────────────────────
        file_handle = default_storage.open(file_obj.storage_key, 'rb')
        mime = file_obj.mime_type or 'application/octet-stream'
        return FileResponse(
            file_handle,
            content_type=mime,
            as_attachment=True,
            filename=file_obj.original_name,
        )


class FileDeleteByTokenView(APIView):
    """
    DELETE /api/v1/files/delete/{share_token}/

    Soft-deletes a file by its public share token.
    Anonymous users: verified by fingerprint match.
    Authenticated users: verified by ownership.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes     = [permissions.AllowAny]

    def delete(self, request, share_token):
        try:
            file_obj = File.objects.get(
                share_token=share_token,
                status__in=(File.Status.READY, File.Status.CLAIMED, File.Status.UPLOADING),
            )
        except File.DoesNotExist:
            return Response(
                {'error': {'code': 'not_found', 'message': 'File not found.'}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not _can_manage_file(request, file_obj):
            return Response(
                {'error': {'code': 'forbidden', 'message': 'You can only delete files you uploaded.'}},
                status=status.HTTP_403_FORBIDDEN,
            )

        _delete_from_storage(file_obj)
        file_obj.status = File.Status.DELETED
        file_obj.save(update_fields=['status', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class ClaimFilesView(APIView):
    """
    POST /api/v1/files/claim/

    Authenticated user claims anonymous uploads made from their device.
    Body: { "visitor_id": "<uuid>" }

    Moves all anonymous files for that fingerprint to the authenticated user,
    subject to their plan storage limit.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = ClaimFilesSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {'error': {'code': 'bad_request', 'message': 'visitor_id required.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        visitor_id = str(serializer.validated_data['visitor_id'])

        # Find all DeviceFingerprint records for this visitor_id
        fps = DeviceFingerprint.objects.filter(visitor_id=visitor_id)
        if not fps.exists():
            return Response({'claimed': 0, 'message': 'No anonymous files found.'})

        # Check plan storage limit before claiming
        plan_cfg  = settings.PLAN_CONFIG[request.user.plan]
        limit     = plan_cfg['storage_limit']
        used      = _get_storage_used(user=request.user)
        from django.db.models import Sum
        anon_size = File.objects.filter(
            fingerprint__in=fps,
            owner__isnull=True,
            status=File.Status.READY,
        ).aggregate(total=Sum('size'))['total'] or 0

        if used + anon_size > limit:
            return Response(
                {
                    'error': {
                        'code':    'storage_full',
                        'message': 'Claiming these files would exceed your storage limit.',
                    }
                },
                status=status.HTTP_507_INSUFFICIENT_STORAGE,
            )

        # Claim files + link fingerprints to user account.
        # Reset retention to the owner's plan (forever for premium+) and clear
        # the anonymous flag — otherwise the file keeps its 24 h anon expiry.
        now            = timezone.now()
        retention_days = plan_cfg.get('retention_days')
        new_expires    = now + timedelta(days=retention_days) if retention_days else None
        claimed = File.objects.filter(
            fingerprint__in=fps,
            owner__isnull=True,
            status=File.Status.READY,
        ).update(
            owner=request.user, status=File.Status.CLAIMED, claimed_at=now,
            is_anonymous=False, expires_at=new_expires,
        )

        fps.filter(user__isnull=True).update(user=request.user)

        return Response({'claimed': claimed, 'message': f'{claimed} file(s) claimed successfully.'})


_FOLDER_PLANS = ('free', 'premium', 'pro', 'promax')
_PAID_PLANS = ('premium', 'pro', 'promax')


class FolderListView(APIView):
    """
    GET  /api/v1/files/folders/       — list user's folders
    POST /api/v1/files/folders/       — create folder (premium+)
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from django.db.models import Count, Q
        folders = (
            Folder.objects.filter(owner=request.user)
            .annotate(file_count=Count(
                'files_in_folder',
                filter=Q(files_in_folder__status__in=(File.Status.READY, File.Status.CLAIMED)),
            ))
            .order_by('name')
        )
        return Response(FolderSerializer(folders, many=True).data)

    def post(self, request):
        if request.user.plan not in _FOLDER_PLANS:
            return Response(
                {'error': {'code': 'plan_required', 'message': 'Folders require a Premium plan or higher.'}},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = FolderSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({'error': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)
        parent = serializer.validated_data.get('parent')
        if parent and parent.owner_id != request.user.pk:
            return Response({'error': 'Parent folder not found.'}, status=status.HTTP_400_BAD_REQUEST)
        folder = serializer.save(owner=request.user)
        return Response(FolderSerializer(folder).data, status=status.HTTP_201_CREATED)


class FolderDetailView(APIView):
    """
    PATCH  /api/v1/files/folders/{id}/  — rename
    DELETE /api/v1/files/folders/{id}/  — delete (files moved to root)
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_folder(self, request, folder_id):
        try:
            return Folder.objects.get(pk=folder_id, owner=request.user), None
        except Folder.DoesNotExist:
            return None, Response({'error': 'Folder not found.'}, status=status.HTTP_404_NOT_FOUND)

    def patch(self, request, folder_id):
        folder, err = self._get_folder(request, folder_id)
        if err:
            return err
        new_name = request.data.get('name', '').strip()
        if not new_name:
            return Response({'error': 'name required.'}, status=status.HTTP_400_BAD_REQUEST)
        folder.name = new_name
        folder.save(update_fields=['name', 'updated_at'])
        return Response(FolderSerializer(folder).data)

    def delete(self, request, folder_id):
        folder, err = self._get_folder(request, folder_id)
        if err:
            return err
        # Move all files in this folder to root (null folder)
        File.objects.filter(folder=folder, owner=request.user).update(folder=None)
        # Delete child folders recursively (only 1 level supported)
        folder.children.all().delete()
        folder.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class FileSettingsView(APIView):
    """
    PATCH /api/v1/files/{file_id}/settings/
    Body: {"password": "<string>" | null, "is_one_time": true|false, "gate_off": true|false}
    All three require Premium+ (the same plans the upload form offers them to).
    gate_off switches the sponsor step off on this file's download page; the file then earns nothing.
    """
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, file_id):
        try:
            file_obj = File.objects.get(
                pk=file_id,
                owner=request.user,
                status__in=(File.Status.READY, File.Status.CLAIMED),
            )
        except File.DoesNotExist:
            return Response({'error': 'File not found.'}, status=status.HTTP_404_NOT_FOUND)

        updated = []

        if 'password' in request.data:
            pw = request.data['password']
            if pw:
                if request.user.plan not in _PAID_PLANS:
                    return Response(
                        {'error': 'Password protection requires a Premium or higher plan.'},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                from django.contrib.auth.hashers import make_password as _hash
                file_obj.password_hash = _hash(pw)
                file_obj.is_password_protected = True
            else:
                file_obj.password_hash = None
                file_obj.is_password_protected = False
            updated += ['password_hash', 'is_password_protected']

        if 'is_one_time' in request.data:
            if request.user.plan not in _PAID_PLANS:
                return Response(
                    {'error': 'One-time links require a Premium or higher plan.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            file_obj.is_one_time = bool(request.data['is_one_time'])
            updated.append('is_one_time')

        if 'gate_off' in request.data:
            if request.user.plan not in _PAID_PLANS:
                return Response(
                    {'error': 'Switching the sponsor step off requires a Premium or higher plan.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if not isinstance(request.data['gate_off'], bool):
                return Response({'error': 'gate_off must be true or false.'}, status=status.HTTP_400_BAD_REQUEST)
            file_obj.gate_off = request.data['gate_off']
            updated.append('gate_off')

        if updated:
            updated.append('updated_at')
            file_obj.save(update_fields=updated)

        return Response(FileDetailSerializer(file_obj, context={'request': request}).data)


class FileMoveView(APIView):
    """
    PATCH /api/v1/files/{file_id}/move/  — move file to a folder (or root)
    Body: {"folder_id": "<uuid>" | null}
    """
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, file_id):
        if request.user.plan not in _FOLDER_PLANS:
            return Response({'error': 'Premium plan required.'}, status=status.HTTP_403_FORBIDDEN)
        try:
            file_obj = File.objects.get(
                pk=file_id,
                owner=request.user,
                status__in=(File.Status.READY, File.Status.CLAIMED),
            )
        except File.DoesNotExist:
            return Response({'error': 'File not found.'}, status=status.HTTP_404_NOT_FOUND)

        folder_id = request.data.get('folder_id')
        if folder_id:
            try:
                folder = Folder.objects.get(pk=folder_id, owner=request.user)
            except Folder.DoesNotExist:
                return Response({'error': 'Folder not found.'}, status=status.HTTP_404_NOT_FOUND)
            file_obj.folder = folder
        else:
            file_obj.folder = None

        file_obj.save(update_fields=['folder', 'updated_at'])
        return Response(FileDetailSerializer(file_obj, context={'request': request}).data)


class ZipBatchDownloadView(APIView):
    """
    POST /api/v1/files/zip/

    Download up to 20 owned files as a single zip archive. Premium+ only.
    Body: {"tokens": ["<share_token>", ...]}
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if request.user.plan not in _FOLDER_PLANS:
            return Response({'error': 'Premium plan required.'}, status=status.HTTP_403_FORBIDDEN)

        tokens = request.data.get('tokens', [])
        if not tokens or not isinstance(tokens, list):
            return Response({'error': 'tokens list required.'}, status=status.HTTP_400_BAD_REQUEST)
        tokens = tokens[:20]

        files = File.objects.filter(
            share_token__in=tokens,
            owner=request.user,
            status__in=(File.Status.READY, File.Status.CLAIMED),
        )
        if not files.exists():
            return Response({'error': 'No accessible files found.'}, status=status.HTTP_404_NOT_FOUND)

        import io, zipfile
        from django.http import HttpResponse

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            seen_names = {}
            for file_obj in files:
                if not default_storage.exists(file_obj.storage_key):
                    continue
                # Deduplicate filenames
                n = file_obj.original_name
                if n in seen_names:
                    seen_names[n] += 1
                    base, ext = os.path.splitext(n)
                    n = f'{base} ({seen_names[n]}){ext}'
                else:
                    seen_names[n] = 0
                with default_storage.open(file_obj.storage_key, 'rb') as fh:
                    zf.writestr(n, fh.read())

        buf.seek(0)
        response = HttpResponse(buf.read(), content_type='application/zip')
        response['Content-Disposition'] = 'attachment; filename="filesterr-batch.zip"'
        return response


# ── helper ───────────────────────────────────────────────────────────────────

def _count_download(request, file_obj):
    """One real download: FileEvent row + atomic download_count (bots don't bump the public counter).
    Previously the frontend ALSO posted a 'download' event (double rows) and that POST bumped
    download_count non-atomically, before the download even started — wrong passwords included."""
    from django.db.models import F
    ua = getattr(request, 'user_agent', None)
    if not (ua and ua.is_bot):
        File.objects.filter(pk=file_obj.pk).update(download_count=F('download_count') + 1)
        _extend_retention(file_obj)
    _record_event(request, file_obj, 'download')


def _retention_days(file_obj):
    """Inactivity window of the file's plan (None = never expires). Mirrors FileSerializer.get_delete_at."""
    if file_obj.is_anonymous:
        plan = 'anonymous'
    elif file_obj.owner_id:
        plan = getattr(file_obj.owner, 'plan', 'free') or 'free'
    else:
        plan = 'free'
    return settings.PLAN_CONFIG.get(plan, {}).get('retention_days')


def _extend_retention(file_obj):
    """A file with a deadline stays alive while people download it (owner 2026-12-09): each real download moves
    expires_at to now + the plan's window. It never shortens a deadline (grace windows, longer windows)."""
    days = _retention_days(file_obj)
    if not days or file_obj.expires_at is None:
        return
    new_expiry = timezone.now() + timedelta(days=days)
    File.objects.filter(pk=file_obj.pk, expires_at__lt=new_expiry).update(expires_at=new_expiry)


def _record_event(request, file_obj, event_type: str):
    """Fire-and-forget analytics event. Never raises."""
    try:
        from apps.analytics.models import FileEvent
        ua_obj    = getattr(request, 'user_agent', None)
        fp_hash   = getattr(request, 'fingerprint', None)
        fp_obj    = DeviceFingerprint.objects.filter(fp_hash=fp_hash).first() if fp_hash else None
        device    = (
            'bot'     if ua_obj and ua_obj.is_bot    else
            'mobile'  if ua_obj and ua_obj.is_mobile else
            'tablet'  if ua_obj and ua_obj.is_tablet else
            'desktop' if ua_obj and ua_obj.is_pc     else 'unknown'
        ) if ua_obj else 'unknown'
        referrer  = request.META.get('HTTP_REFERER', '')[:2048] or None

        # Real geo + proxy/VPN via ip-api on the ACTUAL client IP (reuse the
        # lookup bot detection may have already cached on request.geo).
        from apps.core.services.geoip import lookup as _geo_lookup, classify as _geo_classify
        ip  = getattr(request, 'client_ip', None)
        geo = getattr(request, 'geo', None) or _geo_lookup(ip or '')
        cls = _geo_classify(geo)
        FileEvent.objects.create(
            file=file_obj,
            fingerprint=fp_obj,
            event_type=event_type,
            ip_address=ip,
            country_code=geo.get('country_code'),
            city=geo.get('city'),
            isp=geo.get('isp'),
            device_type=device,
            browser=str(ua_obj.browser.family) if ua_obj else None,
            os=str(ua_obj.os.family) if ua_obj else None,
            referrer=referrer,
            is_bot=bool(ua_obj and ua_obj.is_bot),
            is_proxy=bool(geo.get('proxy')),
            is_vpn=cls['is_vpn'],
            is_hosting=bool(geo.get('hosting')),
            connection_type=cls['connection_type'],
        )
    except Exception:
        # never break a download for analytics — but never hide the failure either
        logger.exception('FileEvent %s for file %s could not be recorded', event_type, file_obj.pk)
