from django.contrib import admin, messages

from .models import PayoutMethod, PayoutRequest, PayoutSettings, PayoutSettingsHistory


@admin.register(PayoutMethod)
class PayoutMethodAdmin(admin.ModelAdmin):
    list_display = ('label', 'code', 'is_active', 'min_amount', 'fee_text', 'account_format', 'sort_order')
    list_editable = ('is_active', 'sort_order')
    prepopulated_fields = {'code': ('label',)}


def _set_status(new_status):
    def action(modeladmin, request, queryset):
        n = 0
        for pr in queryset.exclude(status__in=(PayoutRequest.PAID, PayoutRequest.REJECTED)):
            pr.status = new_status
            pr.save()   # save() stamps processed_at and emails the user on paid / rejected
            n += 1
        modeladmin.message_user(request, f'{n} request(s) marked {new_status}. Paid or rejected ones were skipped.',
                                messages.SUCCESS)
    action.__name__ = f'mark_{new_status}'
    action.short_description = f'Mark selected as {new_status}'
    return action


@admin.register(PayoutRequest)
class PayoutRequestAdmin(admin.ModelAdmin):
    list_display = ('requested_at', 'user', 'amount', 'method_label', 'account', 'status', 'is_priority', 'processed_at')
    list_filter = ('status', 'is_priority', 'method')
    search_fields = ('user__email', 'account', 'tx_hash')
    ordering = ('-is_priority', 'requested_at')
    readonly_fields = ('id', 'user', 'amount', 'method', 'method_label', 'account', 'is_priority', 'ip_address',
                       'requested_at', 'processed_at')
    fields = ('id', 'user', 'amount', 'method_label', 'account', 'status', 'tx_hash', 'note', 'is_priority',
              'ip_address', 'requested_at', 'processed_at')
    actions = [_set_status(PayoutRequest.APPROVED), _set_status(PayoutRequest.PROCESSING),
               _set_status(PayoutRequest.PAID), _set_status(PayoutRequest.REJECTED)]

    def has_add_permission(self, request):
        return False   # requests come from users; an admin-made row would bypass the balance checks


@admin.register(PayoutSettings)
class PayoutSettingsAdmin(admin.ModelAdmin):
    list_display = ('user', 'method', 'account', 'updated_at')
    search_fields = ('user__email', 'account')
    readonly_fields = ('user', 'method', 'account', 'updated_at')

    def has_add_permission(self, request):
        return False


@admin.register(PayoutSettingsHistory)
class PayoutSettingsHistoryAdmin(admin.ModelAdmin):
    list_display = ('changed_at', 'user', 'old_method', 'new_method', 'old_account', 'new_account', 'ip_address')
    search_fields = ('user__email', 'old_account', 'new_account')
    readonly_fields = [f.name for f in PayoutSettingsHistory._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
