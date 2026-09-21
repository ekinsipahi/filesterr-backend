from django.contrib import admin
from .models import FileEvent


@admin.register(FileEvent)
class FileEventAdmin(admin.ModelAdmin):
    list_display  = ('event_type', 'file_name', 'device_type', 'connection_type', 'country_code', 'city', 'isp', 'is_proxy', 'is_vpn', 'is_bot', 'created_at')
    # Low-cardinality filters only (country_code was a full-table DISTINCT scan).
    list_filter   = ('event_type', 'device_type', 'connection_type', 'is_proxy', 'is_vpn', 'is_bot')
    search_fields = ('file__original_name', 'ip_address', 'country_code', 'isp')
    ordering      = ('-created_at',)
    list_select_related = ('file',)      # file_name per row → one JOIN, not N+1
    show_full_result_count = False
    list_per_page = 50
    readonly_fields = tuple(f.name for f in FileEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description='File')
    def file_name(self, obj):
        return obj.file.original_name if obj.file_id else '—'
