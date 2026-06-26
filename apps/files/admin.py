from django.contrib import admin
from django.utils.html import format_html
from .models import File, Folder


@admin.register(Folder)
class FolderAdmin(admin.ModelAdmin):
    list_display  = ('name', 'owner_link', 'parent_name', 'file_count_col', 'created_at')
    search_fields = ('name', 'owner__email')
    ordering      = ('owner', 'name')
    readonly_fields = ('id', 'created_at', 'updated_at')

    @admin.display(description='Owner')
    def owner_link(self, obj):
        return format_html(
            '<a href="/admin/users/user/{}/change/">{}</a>',
            obj.owner_id, obj.owner.email,
        )

    @admin.display(description='Parent folder')
    def parent_name(self, obj):
        return obj.parent.name if obj.parent_id else '—'

    @admin.display(description='Files')
    def file_count_col(self, obj):
        return obj.files_in_folder.filter(status__in=('ready', 'claimed')).count()


@admin.register(File)
class FileAdmin(admin.ModelAdmin):
    list_display  = ('original_name', 'size_display_col', 'status_badge', 'owner_link', 'fp_link', 'mime_type', 'download_count', 'folder_name', 'is_one_time', 'expires_at', 'created_at')
    list_filter   = ('status', 'is_anonymous', 'is_password_protected', 'is_one_time', 'mime_type')
    search_fields = ('original_name', 'owner__email', 'storage_key')
    ordering      = ('-created_at',)
    readonly_fields = ('id', 'share_token', 'download_count', 'claimed_at', 'created_at', 'updated_at')
    date_hierarchy = 'created_at'

    fieldsets = (
        ('File', {'fields': ('id', 'original_name', 'storage_key', 'mime_type', 'size', 'status')}),
        ('Ownership', {'fields': ('owner', 'fingerprint', 'is_anonymous', 'claimed_at', 'folder')}),
        ('Sharing', {'fields': ('share_token', 'download_count', 'expires_at', 'is_password_protected', 'password_hash', 'is_one_time')}),
        ('Timestamps', {'fields': ('created_at', 'updated_at')}),
    )

    @admin.display(description='Folder')
    def folder_name(self, obj):
        return obj.folder.name if obj.folder_id else '—'

    @admin.display(description='Size')
    def size_display_col(self, obj):
        size = obj.size
        for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
            if size < 1024:
                return f'{size:.1f} {unit}'
            size /= 1024
        return f'{size:.1f} PB'

    @admin.display(description='Status')
    def status_badge(self, obj):
        colors = {
            'uploading':  '#f59e0b',
            'ready':      '#22c55e',
            'claimed':    '#6366f1',
            'deleted':    '#6b7280',
            'quarantine': '#ef4444',
        }
        color = colors.get(obj.status, '#6b7280')
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;border-radius:9999px;font-size:11px;font-weight:600">{}</span>',
            color, obj.get_status_display(),
        )

    @admin.display(description='Owner')
    def owner_link(self, obj):
        if not obj.owner_id:
            return '—'
        return format_html(
            '<a href="/admin/users/user/{}/change/">{}</a>',
            obj.owner_id, obj.owner.email,
        )

    @admin.display(description='Fingerprint')
    def fp_link(self, obj):
        if not obj.fingerprint_id:
            return '—'
        return format_html(
            '<a href="/admin/core/devicefingerprint/{}/change/">{}</a>',
            obj.fingerprint_id, str(obj.fingerprint.fp_hash[:10]) + '…',
        )
