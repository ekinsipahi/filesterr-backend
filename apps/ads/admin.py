from django.contrib import admin, messages
from django.utils.html import format_html

from .models import AdNetwork, AdNetworkStats, AdImpression


class AdNetworkStatsInline(admin.TabularInline):
    model        = AdNetworkStats
    extra        = 0
    fields       = ('segment', 'alpha', 'beta', 'impressions', 'total_revenue', 'updated_at')
    readonly_fields = ('updated_at',)


@admin.register(AdNetwork)
class AdNetworkAdmin(admin.ModelAdmin):
    list_display  = ('display_name', 'name', 'status_badge', 'priority', 'created_at')
    list_filter   = ('status',)
    search_fields = ('name', 'display_name')
    ordering      = ('priority',)
    inlines       = [AdNetworkStatsInline]
    actions       = ['pull_stats_now', 'decay_params_now']

    @admin.display(description='Status')
    def status_badge(self, obj):
        colors = {'active': '#22c55e', 'inactive': '#ef4444', 'testing': '#f59e0b'}
        color  = colors.get(obj.status, '#6b7280')
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;border-radius:9999px;font-size:11px;font-weight:600">{}</span>',
            color, obj.get_status_display()
        )

    @admin.action(description='Pull ad stats from all networks (yesterday)')
    def pull_stats_now(self, request, queryset):
        try:
            from .tasks import pull_ad_stats
            pull_ad_stats()
            self.message_user(request, 'Stats pulled successfully.', messages.SUCCESS)
        except Exception as e:
            self.message_user(request, f'Pull failed: {e}', messages.ERROR)

    @admin.action(description='Decay bandit params (apply decay factor)')
    def decay_params_now(self, request, queryset):
        try:
            from .bandit import sampler
            sampler.decay_all()
            self.message_user(request, 'Bandit params decayed.', messages.SUCCESS)
        except Exception as e:
            self.message_user(request, f'Decay failed: {e}', messages.ERROR)


@admin.register(AdNetworkStats)
class AdNetworkStatsAdmin(admin.ModelAdmin):
    list_display   = ('network', 'segment', 'alpha', 'beta', 'impressions', 'avg_cpm_display', 'updated_at')
    list_filter    = ('network',)
    search_fields  = ('segment',)
    readonly_fields = ('updated_at',)

    @admin.display(description='Avg CPM')
    def avg_cpm_display(self, obj):
        return f'${obj.avg_cpm:.4f}'


@admin.register(AdImpression)
class AdImpressionAdmin(admin.ModelAdmin):
    list_display   = ('short_id', 'network', 'slot', 'segment', 'filled', 'cpm_display', 'strategy', 'created_at')
    list_filter    = ('network', 'slot', 'filled', 'strategy')
    search_fields  = ('segment',)
    readonly_fields = ('id', 'created_at')
    date_hierarchy = 'created_at'

    @admin.display(description='ID')
    def short_id(self, obj):
        return str(obj.id)[:8] + '…'

    @admin.display(description='CPM')
    def cpm_display(self, obj):
        if obj.cpm is None:
            return format_html('<span style="color:#9ca3af">pending</span>')
        color = '#22c55e' if obj.cpm >= 1.0 else '#f59e0b'
        return format_html('<span style="color:{}">${:.3f}</span>', color, obj.cpm)
