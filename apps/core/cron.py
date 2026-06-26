"""
Cron trigger endpoint — Redis/Celery olmayan ortamlar için.

POST /api/v1/cron/
Headers: Authorization: Bearer <CRON_SECRET>
Body:    {"task": "<task_name>"}

Desteklenen task'lar:
  pull_ad_stats          — saatlik, ad CPM verisini çeker
  decay_bandit_params    — günlük, bandit param'larını yumuşatır
  cleanup_expired_files  — saatlik, süresi dolmuş dosyaları siler
  send_expiry_reminders  — günlük, yaklaşan son gün bildirimlerini gönderir

Dış cron servisleri (cron-job.org, GitHub Actions, UptimeRobot):
  Her saat:  pull_ad_stats + cleanup_expired_files
  Her gün:   decay_bandit_params + send_expiry_reminders
"""
import logging

from django.conf import settings
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import permissions, status

logger = logging.getLogger(__name__)

SUPPORTED_TASKS = {
    'pull_ad_stats',
    'decay_bandit_params',
    'cleanup_expired_files',
    'send_expiry_reminders',
}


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
            _run_task(task)
            return Response({'ok': True, 'task': task})
        except Exception as exc:
            logger.exception('Cron task %s failed', task)
            return Response({'error': str(exc)}, status=500)


def _run_task(task: str):
    if task == 'pull_ad_stats':
        from apps.ads.tasks import pull_ad_stats
        pull_ad_stats()

    elif task == 'decay_bandit_params':
        from apps.ads.bandit import sampler
        sampler.decay_all()

    elif task == 'cleanup_expired_files':
        from django.core.management import call_command
        call_command('cleanup_expired_files')

    elif task == 'send_expiry_reminders':
        from django.core.management import call_command
        call_command('send_expiry_reminders')
