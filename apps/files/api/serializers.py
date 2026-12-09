from datetime import timedelta

from django.conf import settings
from rest_framework import serializers

from apps.files.models import File, Folder


class FileUploadSerializer(serializers.Serializer):
    file        = serializers.FileField()
    expires_in  = serializers.IntegerField(required=False, min_value=0, max_value=365)  # days, 0 = never
    password    = serializers.CharField(required=False, allow_blank=True, max_length=128, write_only=True)
    is_one_time = serializers.BooleanField(required=False, default=False)
    folder_id   = serializers.UUIDField(required=False, allow_null=True)


class FolderSerializer(serializers.ModelSerializer):
    file_count = serializers.SerializerMethodField()

    class Meta:
        model  = Folder
        fields = ('id', 'name', 'parent', 'file_count', 'created_at')
        read_only_fields = ('id', 'file_count', 'created_at')

    def get_file_count(self, obj):
        # Prefer annotated value (set by FolderListView to avoid N+1)
        if hasattr(obj, 'file_count'):
            return obj.file_count
        return obj.files_in_folder.filter(
            status__in=(File.Status.READY, File.Status.CLAIMED)
        ).count()


class FileDetailSerializer(serializers.ModelSerializer):
    share_url    = serializers.SerializerMethodField()
    owner_email  = serializers.SerializerMethodField()
    is_expired   = serializers.BooleanField(read_only=True)
    size_display = serializers.SerializerMethodField()

    class Meta:
        model  = File
        fields = (
            'id', 'original_name', 'mime_type', 'size', 'size_display',
            'status', 'is_anonymous', 'share_token', 'share_url',
            'download_count', 'expires_at', 'is_expired',
            'is_password_protected', 'is_one_time', 'gate_off', 'owner_email',
            'folder', 'claimed_at', 'created_at', 'updated_at',
        )
        read_only_fields = fields

    def get_share_url(self, obj):
        request = self.context.get('request')
        base = f'{request.scheme}://{request.get_host()}' if request else getattr(settings, 'FRONTEND_URL', '')
        return f'{base}/f/{obj.share_token}'

    def get_owner_email(self, obj):
        return obj.owner.email if obj.owner_id else None

    def get_size_display(self, obj):
        return _fmt_size(obj.size)


class FilePublicSerializer(serializers.ModelSerializer):
    """
    What ANYONE holding a share link may see (GET /files/public/<token>/).
    SECURITY: never the uploader's email, the internal file id (it unlocks the
    private /files/<id>/ endpoints), status or folder.
    `ads` = this file's download page carries ads/gates (owner is not on a paid plan).
    """
    share_url    = serializers.SerializerMethodField()
    is_expired   = serializers.BooleanField(read_only=True)
    size_display = serializers.SerializerMethodField()
    ads          = serializers.SerializerMethodField()

    class Meta:
        model  = File
        fields = (
            'original_name', 'mime_type', 'size', 'size_display',
            'share_token', 'share_url', 'download_count', 'expires_at', 'is_expired',
            'is_password_protected', 'is_one_time', 'created_at', 'ads',
        )
        read_only_fields = fields

    def get_share_url(self, obj):
        request = self.context.get('request')
        base = f'{request.scheme}://{request.get_host()}' if request else getattr(settings, 'FRONTEND_URL', '')
        return f'{base}/f/{obj.share_token}'

    def get_size_display(self, obj):
        return _fmt_size(obj.size)

    def get_ads(self, obj):
        return file_has_ads(obj)


PAID_PLANS = ('premium', 'pro', 'promax')


def file_has_ads(file_obj) -> bool:
    """
    Whether this file's download page carries the sponsor step and ads (owner 2026-12-09).
    It does on every plan, because that is what earns the owner money. Only a paid-plan owner can switch it off,
    per file (File.gate_off); the file then earns nothing. A switch left on by an owner who is no longer on a
    paid plan does not count.
    """
    if not file_obj.owner_id or not getattr(file_obj, 'gate_off', False):
        return True
    return getattr(file_obj.owner, 'plan', 'free') not in PAID_PLANS


class FileListSerializer(serializers.ModelSerializer):
    share_url    = serializers.SerializerMethodField()
    size_display = serializers.SerializerMethodField()
    delete_at    = serializers.SerializerMethodField()

    class Meta:
        model  = File
        fields = (
            'id', 'original_name', 'mime_type', 'size', 'size_display',
            'status', 'share_token', 'share_url', 'download_count',
            'expires_at', 'delete_at', 'is_password_protected', 'is_one_time',
            'gate_off', 'folder', 'created_at',
        )
        read_only_fields = fields

    def get_share_url(self, obj):
        request = self.context.get('request')
        base = f'{request.scheme}://{request.get_host()}' if request else getattr(settings, 'FRONTEND_URL', '')
        return f'{base}/f/{obj.share_token}'

    def get_size_display(self, obj):
        return _fmt_size(obj.size)

    def get_delete_at(self, obj):
        plan = 'anonymous' if obj.is_anonymous else getattr(obj.owner, 'plan', 'free') if obj.owner_id else 'free'
        cfg = settings.PLAN_CONFIG.get(plan, {})
        retention_days = cfg.get('retention_days')
        if not retention_days:
            return None  # paid plan = unlimited retention
        if obj.expires_at:
            return obj.expires_at
        return obj.created_at + timedelta(days=retention_days)


class ClaimFilesSerializer(serializers.Serializer):
    visitor_id = serializers.UUIDField()


def _fmt_size(size: int) -> str:
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024:
            return f'{size:.1f} {unit}'
        size /= 1024
    return f'{size:.1f} PB'
