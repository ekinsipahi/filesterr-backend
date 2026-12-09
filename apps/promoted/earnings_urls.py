from django.urls import path

from .earnings_views import EarningsRatesView, MyEarningsView

urlpatterns = [
    path("rates/", EarningsRatesView.as_view(), name="earnings-rates"),
    path("me/",    MyEarningsView.as_view(),    name="earnings-me"),
]
