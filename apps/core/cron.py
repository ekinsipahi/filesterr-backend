"""
Cron trigger endpoint — Redis/Celery olmayan ortamlar için.

POST /api/v1/cron/
Headers: Authorization: Bearer <CRON_SECRET>
Body:    {"task": "<task_name>"}

Desteklenen task'lar:
  daily_maintenance      — SIRAYLA: expire_lapsed_plans → send_file_expiry_reminders →
                           send_winback_emails → cleanup_expired_files →
                           purge_orphaned_r2 → send_expiry_reminders
  expire_lapsed_plans    — süresi dolmuş KRİPTO planlarını free'ye düşürür + grace başlatır
                           (Paddle webhook'la, kripto request beklemeden bununla düşer)
  send_file_expiry_reminders — free dosyaları için "24 saat sonra silinecek" maili
  send_winback_emails    — eski premium dosyaları grace penceresinde: 14. günde
                           satış odaklı, son gün "yarın siliniyor" reactivation maili
  cleanup_expired_files  — süresi dolmuş dosyaları siler (tek tek tetiklenebilir)
  purge_orphaned_r2      — R2'de kalıp DB'de canlı kaydı olmayan dosyaları siler
  send_expiry_reminders  — yaklaşan son gün abonelik bildirimlerini gönderir
  pull_ad_stats / decay_bandit_params — KULLANILMIYOR (cron'a eklenmeyecek)

Dış cron servisi (cron-job.org):
  Günde 1 kez:  POST /api/v1/cron/?secret=<CRON_SECRET>&task=daily_maintenance
"""
import logging

from django.conf import settings
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import permissions, status

logger = logging.getLogger(__name__)

SUPPORTED_TASKS = {
    'daily_maintenance',
    'expire_lapsed_plans',
    'send_file_expiry_reminders',
    'send_winback_emails',
    'cleanup_expired_files',
    'purge_orphaned_r2',
    'send_expiry_reminders',
    # ads tasks kept callable but no longer scheduled
    'pull_ad_stats',
    'decay_bandit_params',
    # promoted gate ⇄ Linksterr (also scheduled in-process, see apps/core/scheduler.py)
    'sync_linksterr',
}

# daily_maintenance bunları bu sırayla çalıştırır:
# önce hatırlatma mailleri (yarın silinecek free dosyaları + eski premium'a win-back),
# sonra temizlik, orphan purge, abonelik hatırlatması.
# ÖNEMLİ: mailler cleanup'tan ÖNCE gitmeli, yoksa "yarın siliniyor" dediğimiz
# dosya aynı turda silinmiş olur.
DAILY_CHAIN = (
    'expire_lapsed_plans',        # önce lapsed kripto planları düşür + grace başlat
    'send_file_expiry_reminders',
    'send_winback_emails',        # grace penceresindeki eski premium'a win-back
    'cleanup_expired_files',
    'purge_orphaned_r2',
    'send_expiry_reminders',
)


class CronTriggerView(APIView):
    # Bypass JWT auth — this endpoint uses its own Bearer secret check below
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]

    def post(self, request):
        # Shared secret auth — accept header OR query param (simpler for cron-job.org)
        secret = getattr(settings, 'CRON_SECRET', '')
        if not secret:
            return Response({'error': 'CRON_SECRET not configured'}, status=500)

        provided = (
            request.query_params.get('secret')
            or request.META.get('HTTP_AUTHORIZATION', '').removeprefix('Bearer ').strip()
        )
        if provided != secret:
            return Response({'error': 'unauthorized'}, status=status.HTTP_403_FORBIDDEN)

        # task can come from query param or body
        task = request.query_params.get('task') or request.data.get('task', '')
        if task not in SUPPORTED_TASKS:
            return Response(
                {'error': f'unknown task; supported: {sorted(SUPPORTED_TASKS)}'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            results = _run_task(task)
            return Response({'ok': True, 'task': task, 'results': results})
        except Exception as exc:
            logger.exception('Cron task %s failed', task)
            return Response({'error': str(exc)}, status=500)


def _run_single(task: str):
    if task == 'pull_ad_stats':
        from apps.ads.tasks import pull_ad_stats
        pull_ad_stats()
    elif task == 'decay_bandit_params':
        from apps.ads.bandit import sampler
        sampler.decay_all()
    else:
        # management commands: cleanup_expired_files, purge_orphaned_r2, send_expiry_reminders
        from django.core.management import call_command
        call_command(task)


def _run_task(task: str) -> dict:
    """Returns per-step results. daily_maintenance runs the chain in order,
    isolating each step so one failure doesn't block the rest."""
    if task == 'daily_maintenance':
        results = {}
        for step in DAILY_CHAIN:
            try:
                _run_single(step)
                results[step] = 'ok'
            except Exception as exc:
                logger.exception('daily_maintenance step %s failed', step)
                results[step] = f'error: {exc}'
        return results

    _run_single(task)
    return {task: 'ok'}
