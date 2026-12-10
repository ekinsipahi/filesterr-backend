from django.urls import path

from .views import PayoutOverviewView, PayoutRequestView, PayoutSettingsView

urlpatterns = [
    path('', PayoutOverviewView.as_view(), name='payouts'),
    path('settings/', PayoutSettingsView.as_view(), name='payout-settings'),
    path('request/', PayoutRequestView.as_view(), name='payout-request'),
]
