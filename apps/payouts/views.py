"""
Payout API for the dashboard.

  GET  /api/v1/payouts/           balance, minimum, methods, the user's saved method, last requests, and
                                  whether (or why not) a request can be made now
  PUT  /api/v1/payouts/settings/  { method, account }   save the payout method
  POST /api/v1/payouts/request/   { amount? }           request a payout (empty amount = whole balance)

Errors answer 400 with {"error": {"code", "message", ...}}; the site translates by code.
"""
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import PayoutMethod, PayoutRequest, PayoutSettings

HISTORY = 20


def _usd(d) -> str:
    return format(d.quantize(services.CENT), 'f')


def _error(e: services.PayoutError):
    return Response({'error': {'code': e.code, 'message': e.code.replace('_', ' '), **e.data}},
                    status=status.HTTP_400_BAD_REQUEST)


def _request_row(pr: PayoutRequest) -> dict:
    return {
        'id': str(pr.id), 'amount_usd': _usd(pr.amount), 'method': pr.method_label or pr.method,
        'account': services.mask(pr.account), 'status': pr.status, 'tx_hash': pr.tx_hash, 'note': pr.note,
        'requested_at': pr.requested_at.isoformat(),
        'processed_at': pr.processed_at.isoformat() if pr.processed_at else None,
    }


def overview(user) -> dict:
    ps = PayoutSettings.objects.select_related('method').filter(user=user).first()
    bal = services.balance(user)
    method = ps.method if ps and ps.method and ps.method.is_active else None
    return {
        'live': services.is_live(user),
        'balance': {k: _usd(v) for k, v in bal.items()},
        'minimum_usd': _usd(services.minimum(user, method)),
        'methods': [{
            'code': m.code, 'label': m.label, 'description': m.description, 'fee_text': m.fee_text,
            'min_usd': _usd(services.minimum(user, m)), 'format': m.account_format,
            'placeholder': m.account_placeholder,
        } for m in PayoutMethod.objects.filter(is_active=True)],
        'settings': {'method': method.code if method else None, 'account': ps.account if ps else ''},
        'requests': [_request_row(pr) for pr in PayoutRequest.objects.filter(user=user)[:HISTORY]],
        'blocked_reason': services.blocked_reason(user, ps, bal),
    }


class PayoutOverviewView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(overview(request.user))


class PayoutSettingsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def put(self, request):
        try:
            services.save_settings(request.user, request.data.get('method'), request.data.get('account'), request)
        except services.PayoutError as e:
            return _error(e)
        return Response(overview(request.user))


class PayoutRequestView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        try:
            pr = services.request_payout(request.user, request.data.get('amount'), request)
        except services.PayoutError as e:
            return _error(e)
        body = overview(request.user)
        body['created'] = _request_row(pr)
        return Response(body, status=status.HTTP_201_CREATED)
