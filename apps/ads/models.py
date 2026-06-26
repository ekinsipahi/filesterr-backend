import uuid
from django.db import models


class AdNetwork(models.Model):
    """
    Her ad network için bir kayıt.
    Yeni network eklemek = sadece buraya kayıt + AdNetworkAdapter implement et.
    """
    class Status(models.TextChoices):
        ACTIVE   = 'active',   'Active'
        INACTIVE = 'inactive', 'Inactive'
        TESTING  = 'testing',  'Testing'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name        = models.CharField(max_length=64, unique=True)   # 'adsense', 'media.net'
    display_name = models.CharField(max_length=128)
    status      = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    priority    = models.PositiveSmallIntegerField(default=0)    # fallback sırası
    config      = models.JSONField(default=dict)                  # publisher_id, slot_id vb.
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ad_networks'
        ordering = ['priority']

    def __str__(self):
        return self.display_name


class AdNetworkStats(models.Model):
    """
    Thompson Sampling için alpha/beta değerleri.
    Segment = geo__device__hour_bucket (örn: 'US__mobile__morning')
    """
    network   = models.ForeignKey(AdNetwork, on_delete=models.CASCADE, related_name='stats')
    segment   = models.CharField(max_length=96, default='global')   # 'US__mobile__morning'
    alpha     = models.FloatField(default=1.0)   # başarı (yüksek CPM)
    beta      = models.FloatField(default=1.0)   # başarısızlık
    impressions = models.BigIntegerField(default=0)
    total_revenue = models.FloatField(default=0.0)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        db_table       = 'ad_network_stats'
        unique_together = ('network', 'segment')

    def __str__(self):
        return f'{self.network.name} | {self.segment}'

    @property
    def avg_cpm(self) -> float:
        if self.impressions == 0:
            return 0.0
        return self.total_revenue / self.impressions * 1000


class AdImpression(models.Model):
    """Her gösterim kaydı — reward güncellemesi için kullanılır."""
    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    network     = models.ForeignKey(AdNetwork, on_delete=models.CASCADE)
    segment     = models.CharField(max_length=96)
    slot        = models.CharField(max_length=32, default='')   # popunder, banner_728x90, …
    strategy    = models.CharField(max_length=32, default='thompson')
    file_id     = models.UUIDField(null=True, blank=True)
    cpm         = models.FloatField(null=True, blank=True)   # stats puller ile gelir
    filled      = models.BooleanField(default=False)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ad_impressions'
        indexes  = [
            models.Index(fields=['network', 'segment', 'created_at']),
            models.Index(fields=['created_at']),   # stats puller date range queries
        ]
