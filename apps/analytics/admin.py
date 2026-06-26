from django.contrib import admin
from .models import FileEvent


@admin.register(FileEvent)
class FileEventAdmin(admin.ModelAdmin):
    list_display  = ('event_type', 'file_name', 'device_type', 'browser', 'os', 'country_code', 'is_bot', 'created_at')
    list_filter   = ('event_type', 'device_type', 'is_bot', 'country_code')
    search_fields = ('file__original_name', 'ip_address', 'browser')
    ordering      = ('-created_at',)
    readonly_fields = tuple(f.name for f in FileEvent._meta.fields)
    date_hierarchy = 'created_at'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description='File')
    def file_name(self, obj):
        return obj.file.original_name if obj.file_id else '—'
