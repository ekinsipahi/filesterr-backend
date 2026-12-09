from django.urls import path

from .views import BackView, ChooseView, ClickView, ConfirmView, GateView, PremiumClickView

urlpatterns = [
    path("",             GateView.as_view(),         name="promoted-gate"),
    path("click/",       ClickView.as_view(),        name="promoted-click"),
    path("confirm/",     ConfirmView.as_view(),      name="promoted-confirm"),
    path("back/",        BackView.as_view(),         name="promoted-back"),
    path("premium/",     PremiumClickView.as_view(), name="promoted-premium"),
    path("choose/",      ChooseView.as_view(),       name="promoted-choose"),
]
