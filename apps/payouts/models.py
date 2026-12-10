"""
Payouts of uploader earnings (owner 2026-12-10: Filesterr's own system, modelled on Linksterr's).

  PayoutMethod          — what can be paid to (PayPal, USDT …), managed in the Django admin.
  PayoutSettings        — the method and account a user saved; every change is logged in PayoutSettingsHistory.
  PayoutRequest         — one withdrawal. The account is copied in when it is made, so a later change of
                          settings never redirects a request that is already open.

Balance (services.balance): confirmed earnings (final, live UploaderEarning rows) − paid − still open.
A rejected request gives its amount back. The owner pays by hand and marks the request in the admin.
"""
import re
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class PayoutMethod(models.Model):
    FORMAT_EMAIL = 'email'
    FORMAT_WALLET = 'wallet'
    FORMAT_PHONE = 'phone'
    FORMAT_TEXT = 'text'
    FORMATS = [
        (FORMAT_EMAIL, 'Email address'),
        (FORMAT_WALLET, 'Crypto wallet address'),
        (FORMAT_PHONE, 'Phone number'),
        (FORMAT_TEXT, 'Free text'),
    ]

    code = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=100, help_text='Shown to users, e.g. "PayPal"')
    description = models.CharField(max_length=300, blank=True, help_text='Short instructions shown under the field')
    fee_text = models.CharField(max_length=100, blank=True, help_text='e.g. "Network fee 1 USDT"')
    min_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('0'),
        help_text='Extra minimum for this method. The plan minimum ($5 Free, $2 paid) always applies.')
    account_format = models.CharField(max_length=10, choices=FORMATS, default=FORMAT_TEXT)
    account_placeholder = models.CharField(max_length=120, blank=True)
    account_prefix = models.CharField(max_length=20, blank=True, help_text='e.g. "T" for TRC-20 addresses')
    account_regex = models.CharField(max_length=200, blank=True, help_text='Optional full-match regex')
    is_active = models.BooleanField(default=True, help_text='Inactive methods are hidden from users')
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'payout_methods'
        ordering = ['sort_order', 'label']

    def __str__(self):
        return f"{'✓' if self.is_active else '✗'} {self.label}"

    def validate_account(self, account: str):
        """None when the account is acceptable, else an error code (the site shows the matching text)."""
        a = (account or '').strip()
        if not a:
            return 'account_required'
        if len(a) > 200:
            return 'account_invalid'
        patterns = {
            self.FORMAT_EMAIL: r'[^@\s]+@[^@\s]+\.[^@\s]+',
            self.FORMAT_WALLET: r'[A-Za-z0-9]{20,120}',
            self.FORMAT_PHONE: r'\+?[0-9][0-9 ()\-]{6,19}',
        }
        pattern = patterns.get(self.account_format)
        if pattern and not re.fullmatch(pattern, a):
            return 'account_invalid'
        if self.account_prefix and not a.startswith(self.account_prefix):
            return 'account_invalid'
        if self.account_regex:
            try:
                if not re.fullmatch(self.account_regex, a):
                    return 'account_invalid'
            except re.error:
                pass   # a broken admin regex must not lock every user out
        return None


class PayoutSettings(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payout_settings')
    method = models.ForeignKey(PayoutMethod, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    account = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'payout_settings'

    def __str__(self):
        return f'{self.user_id} → {self.method.label if self.method else "—"}'


class PayoutSettingsHistory(models.Model):
    """Every change of payout method or account, with where it came from (account-takeover trail)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payout_history')
    old_method = models.CharField(max_length=50, blank=True)
    new_method = models.CharField(max_length=50, blank=True)
    old_account = models.CharField(max_length=200, blank=True)
    new_account = models.CharField(max_length=200, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'payout_settings_history'
        ordering = ['-changed_at']
        verbose_name_plural = 'payout settings history'


class PayoutRequest(models.Model):
    PENDING = 'pending'
    APPROVED = 'approved'
    PROCESSING = 'processing'
    PAID = 'paid'
    REJECTED = 'rejected'
    STATUSES = [
        (PENDING, 'Pending'),
        (APPROVED, 'Approved'),
        (PROCESSING, 'Processing'),
        (PAID, 'Paid'),
        (REJECTED, 'Rejected'),
    ]
    OPEN = (PENDING, APPROVED, PROCESSING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payout_requests')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=50)
    method_label = models.CharField(max_length=100, blank=True)
    account = models.CharField(max_length=200)
    status = models.CharField(max_length=12, choices=STATUSES, default=PENDING, db_index=True)
    is_priority = models.BooleanField(default=False, help_text='Paid plan when requested: handle first')
    tx_hash = models.CharField(max_length=200, blank=True, help_text='Transaction id / reference, shown to the user')
    note = models.CharField(max_length=300, blank=True, help_text='Shown to the user (e.g. why it was rejected)')
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'payout_requests'
        ordering = ['-requested_at']
        indexes = [models.Index(fields=['user', 'status']), models.Index(fields=['status', 'requested_at'])]

    def __str__(self):
        return f'{self.user_id} ${self.amount} [{self.status}]'

    def save(self, *args, **kwargs):
        old = None
        if not self._state.adding:
            old = PayoutRequest.objects.filter(pk=self.pk).values_list('status', flat=True).first()
        if self.status in (self.PAID, self.REJECTED) and not self.processed_at:
            self.processed_at = timezone.now()
        super().save(*args, **kwargs)
        if old and old != self.status and self.status in (self.PAID, self.REJECTED):
            from .notifications import notify_user_status
            notify_user_status(self)
