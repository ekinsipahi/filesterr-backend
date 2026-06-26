from django.urls import path
from .views import VisitorIdentifyView, VisitorCheckUploadView
from .cron import CronTriggerView

urlpatterns = [
    path('identify/',     VisitorIdentifyView.as_view(),    name='visitor-identify'),
    path('check-upload/', VisitorCheckUploadView.as_view(), name='visitor-check-upload'),
]
