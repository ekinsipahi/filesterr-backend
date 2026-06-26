import uuid
from django.db import models
from django.conf import settings


class Payment(models.Model):

    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending'
        WAITING   = 'waiting',   'Waiting for payment'
        CONFIRMING = 'confirming', 'Confirming'
        CONFIRMED = 'confirmed', 'Confirmed'
        FINISHED  = 'finished',  'Finished'
        FAILED    = 'failed',    'Failed'
        EXPIRED   = 'expired',   'Expired'
        REFUNDED  = 'refunded',  'Refunded'

    class BillingPeriod(models.TextChoices):
        MONTHLY = 'monthly', 'Monthly'
        ANNUAL  = 'annual',  'Annual'

    ACTIVE_STATUSES = {'confirmed', 'finished'}

    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user             = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='payments',
    )
    plan             = models.CharField(max_length=16)          # 'premium' | 'pro' | 'promax'
    billing_period   = models.CharField(
        max_length=8,
        choices=BillingPeriod.choices,
        default=BillingPeriod.MONTHLY,
    )
    amount_usd       = models.DecimalField(max_digits=8, decimal_places=2)
    provider         = models.CharField(max_length=32, default='nowpayments')
    provider_pay_id  = models.CharField(max_length=128, null=True, blank=True)  # NOWPayments id
    provider_order_id = models.CharField(max_length=64, null=True, blank=True)  # our UUID as string
    status           = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at       = models.DateTimeField(auto_now_add=True)
    activated_at     = models.DateTimeField(null=True, blank=True)
    expires_at       = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'payments'
        ordering = ['-created_at']
        indexes  = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['provider_pay_id']),
            models.Index(fields=['provider_order_id']),
        ]

    def __str__(self):
        return f'{self.user_id} | {self.plan} | {self.status}'

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE_STATUSES


class WebhookLog(models.Model):
    """
    Raw log of every incoming NOWPayments IPN webhook.
    Written before any processing so nothing is ever lost.
    """
    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # IDs from the payload (denormalized for easy filtering)
    order_id         = models.CharField(max_length=64, blank=True, default='')   # our Payment UUID
    provider_pay_id  = models.CharField(max_length=128, blank=True, default='')  # NOWPayments id
    np_status        = models.CharField(max_length=32, blank=True, default='')   # payment_status field
    # Integrity
    signature_valid  = models.BooleanField(default=False)
    # Processing outcome
    processed        = models.BooleanField(default=False)
    error            = models.TextField(blank=True, default='')
    # Raw data
    payload          = models.JSONField(default=dict)
    ip_address       = models.GenericIPAddressField(null=True, blank=True)
    created_at       = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'payment_webhook_logs'
        ordering = ['-created_at']
        indexes  = [
            models.Index(fields=['order_id']),
            models.Index(fields=['provider_pay_id']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return f'Webhook {str(self.id)[:8]} | {self.np_status} | sig={self.signature_valid}'
