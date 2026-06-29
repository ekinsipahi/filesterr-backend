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
            'is_password_protected', 'is_one_time', 'owner_email',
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
            'folder', 'created_at',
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
