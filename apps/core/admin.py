from django.contrib import admin
from django.utils.html import format_html
from .models import DeviceFingerprint, MediaFireAccount


@admin.register(DeviceFingerprint)
class DeviceFingerprintAdmin(admin.ModelAdmin):
    list_display  = ('fp_short', 'ua_device', 'ua_browser', 'ua_os', 'ip_address', 'user_link', 'risk_badge', 'bot_proxy', 'seen_count', 'last_seen_at')
    list_filter   = ('ua_device', 'is_bot', 'is_proxy', 'is_blocked')
    search_fields = ('fp_hash', 'ip_address', 'user__email', 'ua_browser')
    ordering      = ('-last_seen_at',)
    readonly_fields = ('id', 'visitor_id', 'fp_hash', 'seen_count', 'created_at', 'last_seen_at')
    actions       = ['block_selected', 'unblock_selected']

    fieldsets = (
        ('Identity', {'fields': ('id', 'fp_hash', 'visitor_id', 'user')}),
        ('Device', {'fields': ('ip_address', 'user_agent', 'ua_browser', 'ua_os', 'ua_device')}),
        ('Detection', {'fields': ('is_bot', 'is_proxy', 'risk_score', 'is_blocked')}),
        ('Activity', {'fields': ('seen_count', 'created_at', 'last_seen_at')}),
    )

    @admin.display(description='Fingerprint')
    def fp_short(self, obj):
        return f'{obj.fp_hash[:12]}…'

    @admin.display(description='User')
    def user_link(self, obj):
        if not obj.user_id:
            return '—'
        return format_html(
            '<a href="/admin/users/user/{}/change/">{}</a>',
            obj.user_id, obj.user.email,
        )

    @admin.display(description='Risk')
    def risk_badge(self, obj):
        color = '#22c55e' if obj.risk_score < 30 else '#f59e0b' if obj.risk_score < 60 else '#ef4444'
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;border-radius:9999px;font-size:11px;font-weight:600">{}</span>',
            color, obj.risk_score,
        )

    @admin.display(description='Bot/Proxy')
    def bot_proxy(self, obj):
        flags = []
        if obj.is_bot:    flags.append('BOT')
        if obj.is_proxy:  flags.append('PROXY')
        if obj.is_blocked: flags.append('BLOCKED')
        if not flags:
            return '—'
        return format_html(
            '<span style="color:#ef4444;font-weight:600;font-size:11px">{}</span>',
            ' · '.join(flags),
        )

    @admin.action(description='Block selected fingerprints')
    def block_selected(self, request, queryset):
        queryset.update(is_blocked=True, risk_score=100)

    @admin.action(description='Unblock selected fingerprints')
    def unblock_selected(self, request, queryset):
        queryset.update(is_blocked=False)


@admin.register(MediaFireAccount)
class MediaFireAccountAdmin(admin.ModelAdmin):
    list_display  = ('email', 'storage_bar', 'is_active', 'token_status', 'created_at')
    list_filter   = ('is_active',)
    search_fields = ('email',)
    ordering      = ('-created_at',)
    readonly_fields = ('id', 'session_token', 'session_token_expires_at', 'created_at', 'updated_at')

    fieldsets = (
        ('Credentials', {'fields': ('id', 'email', 'password')}),
        ('Storage', {'fields': ('used_bytes', 'storage_limit_bytes')}),
        ('Session', {'fields': ('session_token', 'session_token_expires_at')}),
        ('Status', {'fields': ('is_active', 'created_at', 'updated_at')}),
    )

    @admin.display(description='Storage used')
    def storage_bar(self, obj):
        pct = round(obj.used_bytes / obj.storage_limit_bytes * 100) if obj.storage_limit_bytes else 0
        color = '#22c55e' if pct < 70 else '#f59e0b' if pct < 90 else '#ef4444'
        used_gb  = obj.used_bytes / 1024 ** 3
        limit_gb = obj.storage_limit_bytes / 1024 ** 3
        return format_html(
            '<span style="font-size:11px">{:.1f} / {:.1f} GB</span> '
            '<span style="background:{};display:inline-block;height:6px;width:{}px;border-radius:3px;vertical-align:middle"></span>',
            used_gb, limit_gb, color, max(2, int(pct * 0.6)),
        )

    @admin.display(description='Token')
    def token_status(self, obj):
        from django.utils import timezone
        if not obj.session_token:
            return '—'
        if obj.session_token_expires_at and obj.session_token_expires_at > timezone.now():
            return format_html('<span style="color:#22c55e;font-weight:600;font-size:11px">VALID</span>')
        return format_html('<span style="color:#f59e0b;font-weight:600;font-size:11px">EXPIRED</span>')
