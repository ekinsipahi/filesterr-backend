from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .authentication import OptionalJWTAuthentication
from .services.visitor import visitor_service


class VisitorIdentifyView(APIView):
    """
    GET /api/v1/visitor/identify/

    Sayfa her açıldığında frontend bunu çağırır.
    Yanıta cookie set eder, ziyaretçiyi tanımlar.

    Response:
    {
      "visitor_id": "uuid",
      "seen_before": true/false,
      "is_authenticated": false,
      "anon_uploads_used": 2,
      "anon_quota_left": 8,
      "can_upload_anonymously": true
    }
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes     = [permissions.AllowAny]

    def get(self, request):
        profile = visitor_service.identify(request)

        # İlk kez görüyorsak işaretle
        if not profile.seen_before:
            visitor_service.mark_seen(profile.visitor_id, request)
            profile.seen_before = True

        response = Response(profile.to_response_dict())

        # Cookie henüz yoksa set et
        if not request.COOKIES.get('fstr_vid'):
            visitor_service.set_cookie(response, profile.visitor_id)

        return response


class VisitorCheckUploadView(APIView):
    """
    POST /api/v1/visitor/check-upload/

    Upload başlamadan önce quota kontrolü.
    Body: {} (boş — cookie + fp'ten zaten tanıyoruz)

    Response:
    {
      "allowed": true,
      "visitor_id": "uuid",
      "anon_quota_left": 7,
      "reason": null   | "quota_exceeded" | "blocked"
    }
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes     = [permissions.AllowAny]

    def post(self, request):
        # Authenticated → her zaman izin ver (plan limiti files app'te kontrol edilir)
        if request.user and request.user.is_authenticated:
            return Response({'allowed': True, 'reason': None})

        profile = visitor_service.identify(request)

        if profile.is_blocked:
            return Response(
                {'allowed': False, 'visitor_id': profile.visitor_id, 'reason': 'blocked'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not profile.can_upload_anonymously:
            return Response(
                {
                    'allowed': False,
                    'visitor_id': profile.visitor_id,
                    'anon_quota_left': 0,
                    'reason': 'quota_exceeded',
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        # Quota'yı tüket (upload başlıyor demek)
        ok = visitor_service.consume_anon_upload(profile.visitor_id)
        if not ok:
            return Response(
                {'allowed': False, 'visitor_id': profile.visitor_id, 'reason': 'quota_exceeded'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        return Response({
            'allowed':          True,
            'visitor_id':       profile.visitor_id,
            'anon_quota_left':  profile.anon_quota_left - 1,
            'reason':           None,
        })
