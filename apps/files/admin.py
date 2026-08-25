from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, Q
from django.contrib import admin
from django.utils.functional import cached_property
from django.utils.html import format_html
from .models import File, Folder


class EstimatedCountPaginator(Paginator):
    """
    Avoid a full COUNT(*) on large tables. For an unfiltered changelist we use
    Postgres' fast row estimate (pg_class.reltuples) instead of counting every
    row; filtered/small lists fall back to the exact count. The admin never
    needs an exact total — this keeps the Files changelist from timing out.
    """
    @cached_property
    def count(self):
        try:
            qs = self.object_list
            # Only estimate when no WHERE filters are applied (plain browse).
            if not qs.query.where.children:
                with connection.cursor() as cur:
                    cur.execute(
                        'SELECT reltuples::bigint FROM pg_class WHERE relname = %s',
                        [qs.model._meta.db_table],
                    )
                    row = cur.fetchone()
                if row and row[0] and int(row[0]) > 1000:
                    return int(row[0])
        except Exception:
            pass
        return super().count


@admin.register(Folder)
class FolderAdmin(admin.ModelAdmin):
    list_display  = ('name', 'owner_link', 'parent_name', 'file_count_col', 'created_at')
    search_fields = ('name', 'owner__email')
    ordering      = ('owner', 'name')
    readonly_fields = ('id', 'created_at', 'updated_at')
    list_select_related = ('owner', 'parent')   # avoid per-row owner/parent queries
    raw_id_fields       = ('owner', 'parent')

    def get_queryset(self, request):
        # Annotate the active-file count once (JOIN + GROUP BY) instead of one
        # extra COUNT query per folder row.
        return super().get_queryset(request).annotate(
            _file_count=Count(
                'files_in_folder',
                filter=Q(files_in_folder__status__in=('ready', 'claimed')),
            )
        )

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
        return obj._file_count


@admin.register(File)
class FileAdmin(admin.ModelAdmin):
    list_display  = ('original_name', 'size_display_col', 'status_badge', 'owner_link', 'fp_link', 'mime_type', 'download_count', 'folder_name', 'is_one_time', 'expires_at', 'created_at')
    # Only cheap, low-cardinality filters. 'mime_type' was removed — as a plain
    # CharField it forced a SELECT DISTINCT full-table scan on every page load.
    list_filter   = ('status', 'is_anonymous', 'is_password_protected', 'is_one_time')
    search_fields = ('original_name', 'owner__email', 'storage_key')
    ordering      = ('-created_at',)
    readonly_fields = ('id', 'share_token', 'download_count', 'claimed_at', 'created_at', 'updated_at')

    # ── Performance ──────────────────────────────────────────────────────────
    # JOIN owner/fingerprint/folder in one query instead of 3 extra queries per
    # row (the changelist renders owner_link / fp_link / folder_name per row).
    list_select_related = ('owner', 'fingerprint', 'folder')
    # Render FKs as ID inputs on the change form — otherwise each edit page loads
    # a <select> of every user / fingerprint / folder.
    raw_id_fields       = ('owner', 'fingerprint', 'folder')
    # Skip the second, full-table COUNT(*) Django runs to show "N total".
    show_full_result_count = False
    list_per_page       = 50
    # Paginate off a fast row estimate instead of COUNT(*) on the whole table.
    paginator           = EstimatedCountPaginator
    # date_hierarchy removed: it issued extra date-truncation scans over the
    # whole (unindexed-on-created_at) table on every changelist load.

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
