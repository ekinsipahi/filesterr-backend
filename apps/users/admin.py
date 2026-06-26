from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.utils.html import format_html
from django import forms
from .models import User


class CustomUserChangeForm(UserChangeForm):
    username = forms.CharField(
        max_length=40, required=False,
        help_text='Optional display name.',
    )

    class Meta(UserChangeForm.Meta):
        model = User
        fields = '__all__'


class CustomUserCreationForm(UserCreationForm):
    username = forms.CharField(max_length=40, required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('email', 'username')


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form     = CustomUserChangeForm
    add_form = CustomUserCreationForm

    list_display  = ('email', 'username', 'plan_badge', 'provider', 'verified_icon', 'is_staff', 'is_active', 'created_at')
    list_filter   = ('plan', 'provider', 'is_email_verified', 'is_staff', 'is_superuser', 'is_active')
    search_fields = ('email', 'username')
    ordering      = ('-created_at',)
    readonly_fields = ('id', 'created_at', 'updated_at')

    fieldsets = (
        ('Account', {'fields': ('id', 'email', 'password')}),
        ('Profile', {'fields': ('username', 'avatar_url', 'plan', 'provider', 'provider_id')}),
        ('Verification', {'fields': ('is_email_verified',)}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Dates', {'fields': ('created_at', 'updated_at')}),
    )

    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'username', 'password1', 'password2', 'plan', 'is_staff', 'is_superuser'),
        }),
    )

    @admin.display(description='Plan')
    def plan_badge(self, obj):
        colors = {
            'anonymous': '#6b7280',
            'free':      '#6b7280',
            'premium':   '#3b82f6',
            'pro':       '#8b5cf6',
            'promax':    '#f59e0b',
        }
        color = colors.get(obj.plan, '#6b7280')
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;border-radius:9999px;font-size:11px;font-weight:600">{}</span>',
            color, obj.get_plan_display()
        )

    @admin.display(description='Verified', boolean=True)
    def verified_icon(self, obj):
        return obj.is_email_verified
