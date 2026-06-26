import json

from django.contrib import admin
from django.utils.html import format_html, escape

from .models import Payment, WebhookLog

_STATUS_COLORS = {
    'pending':    '#6b7280',
    'waiting':    '#f59e0b',
    'confirming': '#3b82f6',
    'confirmed':  '#10b981',
    'finished':   '#10b981',
    'failed':     '#ef4444',
    'expired':    '#ef4444',
    'refunded':   '#f97316',
}

_PLAN_COLORS = {
    'premium': '#f59e0b',
    'pro':     '#8b5cf6',
    'promax':  '#a855f7',
}


def _badge(text, color):
    return format_html(
        '<span style="background:{};color:#fff;padding:2px 8px;border-radius:9999px;font-size:11px;font-weight:600">{}</span>',
        color, text,
    )


# ── Payment ───────────────────────────────────────────────────────────────────

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display   = ('user_email', 'plan_badge', 'billing_period', 'amount_usd', 'status_badge', 'provider', 'created_at', 'expires_at')
    list_filter    = ('status', 'plan', 'billing_period', 'provider')
    search_fields  = ('user__email', 'provider_pay_id', 'provider_order_id')
    readonly_fields = (
        'id', 'user', 'plan', 'billing_period', 'amount_usd',
        'provider', 'provider_pay_id', 'provider_order_id',
        'created_at', 'activated_at', 'expires_at',
    )
    ordering       = ('-created_at',)
    list_per_page  = 50
    date_hierarchy = 'created_at'

    fieldsets = (
        ('Payment', {
            'fields': ('id', 'user', 'plan', 'billing_period', 'amount_usd', 'status'),
        }),
        ('Provider', {
            'fields': ('provider', 'provider_pay_id', 'provider_order_id'),
        }),
        ('Timeline', {
            'fields': ('created_at', 'activated_at', 'expires_at'),
        }),
    )

    @admin.display(description='User', ordering='user__email')
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description='Plan')
    def plan_badge(self, obj):
        color = _PLAN_COLORS.get(obj.plan, '#6b7280')
        label = 'Pro Max' if obj.plan == 'promax' else obj.plan.capitalize()
        return _badge(label, color)

    @admin.display(description='Status')
    def status_badge(self, obj):
        return _badge(obj.status, _STATUS_COLORS.get(obj.status, '#6b7280'))


# ── Webhook Log ───────────────────────────────────────────────────────────────

@admin.register(WebhookLog)
class WebhookLogAdmin(admin.ModelAdmin):
    list_display   = (
        'short_id', 'created_at', 'np_status_badge',
        'sig_badge', 'processed_badge', 'order_id_short',
        'provider_pay_id', 'error_preview',
    )
    list_filter    = ('signature_valid', 'processed', 'np_status')
    search_fields  = ('order_id', 'provider_pay_id', 'error')
    readonly_fields = (
        'id', 'order_id', 'provider_pay_id', 'np_status',
        'signature_valid', 'processed', 'error',
        'ip_address', 'created_at', 'payload_pretty',
    )
    ordering       = ('-created_at',)
    list_per_page  = 100
    date_hierarchy = 'created_at'

    fieldsets = (
        ('Webhook', {
            'fields': ('id', 'created_at', 'ip_address'),
        }),
        ('IDs', {
            'fields': ('order_id', 'provider_pay_id', 'np_status'),
        }),
        ('Result', {
            'fields': ('signature_valid', 'processed', 'error'),
        }),
        ('Raw Payload', {
            'fields': ('payload_pretty',),
            'classes': ('collapse',),
        }),
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False  # read-only log

    @admin.display(description='ID')
    def short_id(self, obj):
        return str(obj.id)[:8] + '…'

    @admin.display(description='Order ID')
    def order_id_short(self, obj):
        if not obj.order_id:
            return '—'
        return obj.order_id[:12] + '…' if len(obj.order_id) > 12 else obj.order_id

    @admin.display(description='NP Status')
    def np_status_badge(self, obj):
        if not obj.np_status:
            return format_html('<span style="color:#9ca3af">—</span>')
        return _badge(obj.np_status, _STATUS_COLORS.get(obj.np_status, '#6b7280'))

    @admin.display(description='Signature')
    def sig_badge(self, obj):
        if obj.signature_valid:
            return format_html('<span style="color:#10b981;font-weight:700">✓ Valid</span>')
        return format_html('<span style="color:#ef4444;font-weight:700">✗ Invalid</span>')

    @admin.display(description='Processed')
    def processed_badge(self, obj):
        if obj.processed:
            return format_html('<span style="color:#10b981;font-weight:700">✓</span>')
        return format_html('<span style="color:#f59e0b;font-weight:700">–</span>')

    @admin.display(description='Error')
    def error_preview(self, obj):
        if not obj.error:
            return format_html('<span style="color:#9ca3af">—</span>')
        short = obj.error[:60] + ('…' if len(obj.error) > 60 else '')
        return format_html('<span style="color:#ef4444">{}</span>', short)

    @admin.display(description='Payload (JSON)')
    def payload_pretty(self, obj):
        try:
            pretty = json.dumps(obj.payload, indent=2, ensure_ascii=False)
        except Exception:
            pretty = str(obj.payload)
        return format_html(
            '<pre style="background:#f4f4f5;padding:12px;border-radius:8px;font-size:12px;'
            'max-height:400px;overflow:auto;white-space:pre-wrap;word-break:break-all">{}</pre>',
            escape(pretty),
        )
