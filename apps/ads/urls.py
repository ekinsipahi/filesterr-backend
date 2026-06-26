from django.urls import path
from .api.views import AdZoneView, AdRewardView

urlpatterns = [
    path('zone/',    AdZoneView.as_view(),   name='ad-zone'),
    path('reward/',  AdRewardView.as_view(),  name='ad-reward'),
]
