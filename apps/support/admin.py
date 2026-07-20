from django.contrib import admin

from .models import Ticket, TicketMessage


class TicketMessageInline(admin.TabularInline):
    model           = TicketMessage
    extra           = 1
    fields          = ('body', 'is_staff', 'author', 'created_at')
    readonly_fields = ('created_at',)


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display  = ('short_id', 'subject', 'user', 'category', 'status', 'updated_at')
    list_filter   = ('status', 'category', 'created_at')
    search_fields = ('subject', 'user__email', 'id')
    readonly_fields = ('id', 'created_at', 'updated_at')
    inlines       = [TicketMessageInline]

    @admin.display(description='ID')
    def short_id(self, obj):
        return str(obj.id)[:8]

    def save_formset(self, request, form, formset, change):
        """When staff adds a reply in the inline, tag it as a staff message."""
        instances = formset.save(commit=False)
        for obj in instances:
            if isinstance(obj, TicketMessage) and obj.pk is None and not obj.author_id:
                obj.is_staff = True
                obj.author   = request.user
            obj.save()
        formset.save_m2m()
        for obj in formset.deleted_objects:
            obj.delete()
