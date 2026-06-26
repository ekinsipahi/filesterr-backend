from django.urls import path
from .api.views import CreatePaymentView, PaymentWebhookView, PaddleWebhookView, PaddlePortalView, PaymentStatusView

urlpatterns = [
    path('create/',                    CreatePaymentView.as_view(),   name='payment-create'),
    path('webhook/',                   PaymentWebhookView.as_view(),  name='payment-webhook'),
    path('paddle/webhook/',            PaddleWebhookView.as_view(),   name='paddle-webhook'),
    path('paddle/portal/',             PaddlePortalView.as_view(),    name='paddle-portal'),
    path('<uuid:payment_id>/status/',  PaymentStatusView.as_view(),   name='payment-status'),
]
