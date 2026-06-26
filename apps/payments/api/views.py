import json
import logging

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.payments.services import NOWPaymentsService
from apps.payments import paddle as paddle_handler

logger = logging.getLogger(__name__)


class CreatePaymentView(APIView):
    """
    POST /api/v1/payments/create/
    Body: { plan, billing_period }
    Response: { payment_id, invoice_url }
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        plan           = request.data.get('plan', '')
        billing_period = request.data.get('billing_period', 'monthly')

        if plan not in ('premium', 'pro', 'promax'):
            return Response(
                {'error': {'code': 'invalid_plan', 'message': 'Invalid plan.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if billing_period not in ('monthly', 'annual'):
            return Response(
                {'error': {'code': 'invalid_billing', 'message': 'Invalid billing period.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = NOWPaymentsService.create_payment(
                user           = request.user,
                plan           = plan,
                billing_period = billing_period,
            )
            return Response(result, status=status.HTTP_201_CREATED)
        except ValueError as e:
            return Response(
                {'error': {'code': 'payment_error', 'message': str(e)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            logger.exception('Failed to create payment for user=%s plan=%s', request.user.id, plan)
            return Response(
                {'error': {'code': 'payment_error', 'message': 'Payment provider error. Please try again.'}},
                status=status.HTTP_502_BAD_GATEWAY,
            )


class PaymentWebhookView(APIView):
    """
    POST /api/v1/payments/webhook/
    Called by NOWPayments IPN. Verifies signature, activates plan on success.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        sig = request.META.get('HTTP_X_NOWPAYMENTS_SIG', '')
        raw = request.body

        ip = (
            request.META.get('HTTP_CF_CONNECTING_IP')
            or request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
            or request.META.get('REMOTE_ADDR')
        )
        ok = NOWPaymentsService.handle_ipn(raw_body=raw, sig_header=sig, ip_address=ip or None)
        if not ok:
            return Response(status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_200_OK)


class PaddlePortalView(APIView):
    """
    GET /api/v1/payments/paddle/portal/
    Returns a one-time Paddle Customer Portal URL for the authenticated user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        url = paddle_handler.get_portal_url(request.user)
        if not url:
            return Response(
                {'error': 'No active Paddle subscription found.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response({'url': url})


class PaddleWebhookView(APIView):
    """
    POST /api/v1/payments/paddle/webhook/
    Called by Paddle Billing. Verifies HMAC-SHA256 signature, activates/deactivates plans.
    """
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]

    def post(self, request):
        raw = request.body
        sig = request.META.get('HTTP_PADDLE_SIGNATURE', '')

        if not paddle_handler.verify_signature(raw, sig):
            logger.warning('Paddle webhook: invalid signature')
            return Response({'error': 'invalid signature'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            return Response({'error': 'invalid JSON'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            paddle_handler.handle_event(payload)
        except Exception:
            logger.exception('Paddle webhook: event handler raised')
            return Response(status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response(status=status.HTTP_200_OK)


class PaymentStatusView(APIView):
    """
    GET /api/v1/payments/{payment_id}/status/
    Returns current payment status for the authenticated user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, payment_id):
        data = NOWPaymentsService.get_payment_status(payment_id, request.user)
        if data is None:
            return Response(
                {'error': {'code': 'not_found', 'message': 'Payment not found.'}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(data)
