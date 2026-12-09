"""
apps/promoted/views.py — the gate API used by Download.vue and the upload widget.

  GET  /api/v1/gate/?placement=download|upload&file=<share_token>&lang=de,en-US[&pl=ru-RU&kb=<8 chars>&tz=Europe/Moscow]
       → {"gate": {...} | null, "reason": "..."}; sets the fstr_did device cookie
       pl/kb/tz = preferred language, keyboard layout, time zone: which campaign goes first (audience.py)
  GET  /api/v1/gate/click/?t=<token>          → 302 to the profile (click counted once)
  POST /api/v1/gate/confirm/  {t, u, ti, ts}  → "I followed" (needs a click first)
  POST /api/v1/gate/back/     {t, s}          → seconds away on the profile (beacon)
  POST /api/v1/gate/premium/  {t}             → visitor chose "Get Premium" on the gate
  POST /api/v1/gate/choose/   {t, p}          → Instagram/TikTok picked from {"choice": {...}}

Beacon/confirm endpoints take no session auth (no CSRF dependency); the signed token
binds them to one exposure on one device.
"""
import logging
import re
from urllib.parse import urlparse

from django.conf import settings
from django.http import HttpResponseRedirect
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from apps.core.authentication import OptionalJWTAuthentication

from . import services

logger = logging.getLogger(__name__)
_UNAME_RE = re.compile(r"^@?([A-Za-z0-9._]{1,30})$")
_TYPING_RE = re.compile(r"^\d{1,4}\.\d{1,7}\.[01]$")


class _BeaconThrottle(AnonRateThrottle):
    scope = "promoted"
    rate = "120/minute"


def _langs(request) -> list:
    raw = request.query_params.get("lang") or ""
    langs = [p.strip() for p in raw.split(",") if p.strip()][:8]
    accept = request.META.get("HTTP_ACCEPT_LANGUAGE", "")
    langs += [p.split(";")[0].strip() for p in accept.split(",") if p.strip()][:5]
    return langs


class GateView(APIView):
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes     = [permissions.AllowAny]

    def get(self, request):
        from apps.files.models import File
        placement = request.query_params.get("placement", "download")
        device, new_device = services.device_from_request(request)

        file_obj = None
        token = (request.query_params.get("file") or "").strip()
        if token:
            try:
                file_obj = File.objects.select_related("owner").filter(share_token=token).first()
            except Exception:  # noqa: BLE001 — malformed UUID
                file_obj = None
        if placement == "download" and (file_obj is None or file_obj.status != File.Status.READY
                                        or file_obj.is_expired):
            response = Response({"gate": None, "reason": "no_file"})
        else:
            if placement == "upload" and file_obj is not None:
                # only link the upload to the exposure when this requester really owns it
                from apps.files.api.views import _can_manage_file
                if not _can_manage_file(request, file_obj):
                    file_obj = None
            try:
                exposure, reason = services.gate_for(request, placement, device, file_obj, allow_choice=True)
            except Exception:  # noqa: BLE001 — a broken gate must never block a download
                logger.exception("promoted gate failed")
                exposure, reason = None, "error"
            if reason == "choice":
                options = exposure["choices"]
                response = Response({"gate": None, "reason": reason, "choice": {
                    "token": services.make_choice_token(device, placement, file_obj, options,
                                                        exposure.get("audience")),
                    "platforms": list(options)}})
            else:
                payload = services.gate_payload(exposure, _langs(request)) if exposure else None
                response = Response({"gate": payload, "reason": reason})
        if new_device:
            services.set_device_cookie(response, device)
        response["Cache-Control"] = "no-store"
        return response


class ChooseView(APIView):
    """The visitor picked Instagram or TikTok → that campaign's gate (impression counted now)."""
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]
    throttle_classes       = [_BeaconThrottle]

    def post(self, request):
        try:
            exposure, reason = services.choose(request, request.data.get("t", ""), request.data.get("p", ""))
        except Exception:  # noqa: BLE001 — never trap the visitor
            logger.exception("promoted choose failed")
            exposure, reason = None, "error"
        if reason in ("invalid_token", "bad_platform"):
            return Response({"gate": None, "reason": reason}, status=status.HTTP_400_BAD_REQUEST)
        payload = services.gate_payload(exposure, _langs(request)) if exposure else None
        response = Response({"gate": payload, "reason": reason})
        response["Cache-Control"] = "no-store"
        return response


class ClickView(APIView):
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]
    throttle_classes       = [_BeaconThrottle]

    def get(self, request):
        exposure = services.exposure_from_token(request, request.query_params.get("t", ""))
        if exposure is None:
            return HttpResponseRedirect(getattr(settings, "FRONTEND_URL", "/") or "/")
        try:
            services.record_click(exposure)
        except Exception:  # noqa: BLE001 — still send the visitor to the profile
            logger.exception("promoted click record failed")
        dest = exposure.campaign.destination()
        if urlparse(dest).scheme not in ("http", "https"):
            dest = "/"
        response = HttpResponseRedirect(dest)
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


class ConfirmView(APIView):
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]
    throttle_classes       = [_BeaconThrottle]

    def post(self, request):
        exposure = services.exposure_from_token(request, request.data.get("t", ""))
        if exposure is None:
            return Response({"ok": False, "error": "invalid_token"}, status=status.HTTP_400_BAD_REQUEST)
        if exposure.campaign.platform in ("instagram", "tiktok") and exposure.campaign.handle:
            m = _UNAME_RE.match(str(request.data.get("u") or "").strip())
            if not m:
                return Response({"ok": False, "error": "username_required"}, status=status.HTTP_400_BAD_REQUEST)
            username = m.group(1)
        else:
            username = ""
        typing = str(request.data.get("ti") or "")
        typing = typing if _TYPING_RE.match(typing) else ""
        turnstile = ""
        site_key = getattr(settings, "TURNSTILE_SITE_KEY", "") if getattr(settings, "PROMOTED_TURNSTILE", True) else ""
        if site_key:
            ts = str(request.data.get("ts") or "")
            if not ts or ts == "skip":
                turnstile = "skip"            # widget never loaded: let them through, don't count it
            else:
                from apps.files.api.views import _verify_turnstile
                turnstile = "ok" if _verify_turnstile(ts, getattr(request, "client_ip", None)) else "fail"
        result = services.record_confirm(exposure, username=username, typing=typing, turnstile=turnstile)
        if result == "not_clicked":
            return Response({"ok": False, "error": "follow_first"}, status=status.HTTP_409_CONFLICT)
        response = Response({"ok": True})
        services.add_done_cookie(request, response, exposure.campaign_id)
        return response


class BackView(APIView):
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]
    throttle_classes       = [_BeaconThrottle]

    def post(self, request):
        exposure = services.exposure_from_token(request, request.data.get("t", ""))
        if exposure is not None:
            services.record_back(exposure, request.data.get("s"))
        return Response(status=status.HTTP_204_NO_CONTENT)


class DwellView(APIView):
    """POST {t, s}: visible seconds on the download page since the gate was shown."""
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]
    throttle_classes       = [_BeaconThrottle]

    def post(self, request):
        exposure = services.exposure_from_token(request, request.data.get("t", ""))
        if exposure is not None:
            services.record_dwell(exposure, request.data.get("s"))
        return Response(status=status.HTTP_204_NO_CONTENT)


class PremiumClickView(APIView):
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]
    throttle_classes       = [_BeaconThrottle]

    def post(self, request):
        exposure = services.exposure_from_token(request, request.data.get("t", ""))
        if exposure is not None:
            services.record_premium_click(exposure)
        return Response(status=status.HTTP_204_NO_CONTENT)
