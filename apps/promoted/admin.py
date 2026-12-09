from django.contrib import admin, messages
from django.db.models import Count, Q
from django.utils.html import format_html

from .models import (PromotedCampaign, PromotedCampaignStatusLog, PromotedDailyStat, PromotedExposure,
                     PromotedSyncState)


class StatusLogInline(admin.TabularInline):
    model = PromotedCampaignStatusLog
    extra = 0
    can_delete = False
    readonly_fields = ("at", "from_status", "to_status", "note", "days_extended")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(PromotedCampaign)
class PromotedCampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "status_badge", "source", "platform", "handle_link", "placements", "countries",
                    "priority", "heat", "impressions", "clicks", "confirms", "premium_clicks", "ctr_pct",
                    "confirm_pct", "enabled_here")
    list_filter = ("status", "source", "platform", "placements", "enabled_here")
    search_fields = ("name", "cta_url", "notes")
    list_editable = ("enabled_here",)
    readonly_fields = ("source", "linksterr_id", "impressions", "clicks", "confirms", "premium_clicks",
                       "created_at", "updated_at")
    inlines = [StatusLogInline]
    actions = ["activate", "pause", "end"]
    fieldsets = (
        (None, {"fields": ("name", "status", "enabled_here", "source", "linksterr_id")}),
        ("Account", {"fields": ("platform", "cta_url", "video_url")}),
        ("Creative (only used when the link has no @handle)",
         {"fields": ("headline", "body", "cta_text", "image_url"), "classes": ("collapse",)}),
        ("Targeting", {"fields": ("placements", "countries", "priority_countries", "priority_languages", "priority",
                                  "heat", "heat_until"),
                       "description": "Order of the offer (same as Linksterr): keyboard in priority_languages > "
                                      "preferred language > English (if listed) or a priority country. No language "
                                      "match → the country decides."}),
        ("Period", {"fields": ("period_start", "period_end", "paid_until", "monthly_price_usd")}),
        ("Counters (clean traffic)", {"fields": ("impressions", "clicks", "confirms", "premium_clicks")}),
        ("Notes", {"fields": ("notes", "created_at", "updated_at")}),
    )

    @admin.display(description="Status")
    def status_badge(self, obj):
        live = obj.is_live() and obj.enabled_here
        color = "#16a34a" if live else {"paused": "#d97706", "ended": "#6b7280"}.get(obj.status, "#2563eb")
        return format_html('<b style="color:{}">{}</b>', color, "LIVE" if live else obj.status)

    @admin.display(description="Account")
    def handle_link(self, obj):
        return format_html('<a href="{}" target="_blank" rel="noopener">@{}</a>', obj.cta_url, obj.handle or "?")

    @admin.display(description="CTR")
    def ctr_pct(self, obj):
        return f"{obj.ctr:.1f}%"

    @admin.display(description="Confirm/click")
    def confirm_pct(self, obj):
        return f"{obj.confirm_rate:.1f}%"

    def save_model(self, request, obj, form, change):
        # status changes go through set_status so they are logged and pauses extend the period
        if change and "status" in form.changed_data:
            new = obj.status
            obj.status = PromotedCampaign.objects.get(pk=obj.pk).status
            super().save_model(request, obj, form, change)
            obj.set_status(new, note=f"admin: {request.user}")
        else:
            super().save_model(request, obj, form, change)

    def _bulk(self, request, queryset, status):
        n = sum(1 for c in queryset if c.set_status(status, note=f"admin: {request.user}"))
        self.message_user(request, f"{n} campaign(s) → {status}", messages.SUCCESS)

    @admin.action(description="Activate")
    def activate(self, request, queryset):
        self._bulk(request, queryset, "active")

    @admin.action(description="Pause")
    def pause(self, request, queryset):
        self._bulk(request, queryset, "paused")

    @admin.action(description="End")
    def end(self, request, queryset):
        self._bulk(request, queryset, "ended")


@admin.register(PromotedDailyStat)
class PromotedDailyStatAdmin(admin.ModelAdmin):
    list_display = ("date", "campaign", "placement", "country", "impressions", "clicks", "confirms",
                    "premium_clicks", "returns", "back_bounce", "back_likely")
    list_filter = ("placement", "date")
    search_fields = ("campaign__name", "country")
    date_hierarchy = "date"
    list_select_related = ("campaign",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(PromotedExposure)
class PromotedExposureAdmin(admin.ModelAdmin):
    list_display = ("first_shown_at", "campaign", "placement", "country", "counted", "shows", "clicked_at",
                    "back_sec", "confirmed_at", "username", "turnstile", "premium_clicked_at")
    list_filter = ("placement", "counted", "turnstile", "is_vpn", "is_proxy", "is_hosting")
    search_fields = ("campaign__name", "username", "device")
    date_hierarchy = "first_shown_at"
    list_select_related = ("campaign",)
    readonly_fields = [f.name for f in PromotedExposure._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PromotedSyncState)
class PromotedSyncStateAdmin(admin.ModelAdmin):
    list_display = ("key", "value", "updated_at")
    readonly_fields = ("key", "value", "updated_at")

    def has_add_permission(self, request):
        return False
