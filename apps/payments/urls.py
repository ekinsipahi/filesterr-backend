from django.urls import path
from .api.views import CreatePaymentView, PaymentWebhookView, PaymentStatusView

urlpatterns = [
    path('create/',                    CreatePaymentView.as_view(),   name='payment-create'),
    path('webhook/',                   PaymentWebhookView.as_view(),  name='payment-webhook'),
    path('<uuid:payment_id>/status/',  PaymentStatusView.as_view(),   name='payment-status'),
]
