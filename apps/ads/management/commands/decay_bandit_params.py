"""
python manage.py decay_bandit_params

Bandit alpha/beta parametrelerini yumuşatır — eski verilerin
ağırlığını düşürür, yeni CPM trendlerine adaptasyonu hızlandırır.
Her gün 1 kez çalıştırılmalı (Celery Beat veya cron endpoint).
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Decay bandit alpha/beta params (run daily)'

    def handle(self, *args, **options):
        from apps.ads.bandit import sampler
        sampler.decay_all()
        self.stdout.write(self.style.SUCCESS('Bandit params decayed.'))
