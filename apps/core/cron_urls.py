from django.urls import path
from .cron import CronTriggerView

urlpatterns = [
    path('', CronTriggerView.as_view(), name='cron-trigger'),
]
