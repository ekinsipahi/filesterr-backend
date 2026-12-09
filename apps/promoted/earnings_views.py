"""
Uploader earnings API for the site (owner 2026-12-09: "dashboard'da kazanç", "nasıl çalıştığını anlat").

  GET /api/v1/earnings/rates/  — public. The numbers the site may print (Premium multiplier, minimum dwell,
                                  payout minimums), straight from Linksterr's rates; {} parts stay out.
  GET /api/v1/earnings/me/     — the logged-in uploader's own verified visitors and earnings.

Linksterr computes every amount (apps/promoted/linksterr.py pulls them into UploaderEarning). While Linksterr runs
in shadow mode (a row's `live` is false) no amount is shown: visitors are, money is not. Only final rows are
"confirmed"; today and yesterday are "pending" and may still change.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from . import linksterr
from .models import UploaderEarning

PREMIUM_PLANS = ("premium", "pro", "promax")
# Same minimums as Linksterr's payouts (owner 2026-12-09): $5 on Free, $2 on any paid plan.
PAYOUT_MIN_USD = {"free": Decimal("5"), "premium": Decimal("2")}
WINDOW_DAYS = 30
TOP_FILES = 50


def _usd(d) -> str:
    return format((d or Decimal(0)).quantize(Decimal("0.01")), "f")


def payout_min(plan: str) -> Decimal:
    return PAYOUT_MIN_USD["premium" if plan in PREMIUM_PLANS else "free"]


class EarningsRatesView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        rates = linksterr.stored_rates()
        body = {
            "available": bool(rates),
            "live": rates.get("live", False),
            "premium_multiplier": rates.get("premium_multiplier"),
            "min_dwell_sec": rates.get("min_dwell_sec"),
            "final_after_days": rates.get("final_after_days"),
            "payout_min_usd": {"free": _usd(PAYOUT_MIN_USD["free"]), "premium": _usd(PAYOUT_MIN_USD["premium"])},
        }
        res = Response(body)
        res["Cache-Control"] = "public, max-age=300"
        return res


class MyEarningsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user = request.user
        today = timezone.now().date()
        since = today - timedelta(days=WINDOW_DAYS - 1)
        mine = UploaderEarning.objects.filter(owner=user)
        live_rows = mine.filter(live=True)
        rates = linksterr.stored_rates()
        live = bool(rates.get("live")) or live_rows.exists()

        recent = mine.filter(date__gte=since)
        tot = recent.aggregate(v=Sum("visitors"), t=Sum("taps"))
        confirmed = live_rows.filter(final=True).aggregate(a=Sum("amount_usd"))["a"]
        pending = live_rows.filter(final=False).aggregate(a=Sum("amount_usd"))["a"]

        by_day = {d["date"]: d for d in recent.values("date").annotate(v=Sum("visitors"))}
        by_day_usd = {d["date"]: d["a"] for d in recent.filter(live=True).values("date").annotate(a=Sum("amount_usd"))}
        days = []
        for i in range(WINDOW_DAYS):
            d = since + timedelta(days=i)
            row = {"date": d.isoformat(), "visitors": (by_day.get(d) or {}).get("v") or 0}
            if live:
                row["amount_usd"] = _usd(by_day_usd.get(d))
            days.append(row)

        files = []
        per_file = (recent.exclude(file=None).values("file_id", "file__original_name", "file__share_token")
                    .annotate(v=Sum("visitors")).order_by("-v")[:TOP_FILES])
        usd_by_file = {r["file_id"]: r["a"] for r in recent.filter(live=True).exclude(file=None)
                       .values("file_id").annotate(a=Sum("amount_usd"))}
        for r in per_file:
            item = {"id": str(r["file_id"]), "name": r["file__original_name"],
                    "share_token": str(r["file__share_token"]), "visitors_30d": r["v"] or 0}
            if live:
                item["amount_usd_30d"] = _usd(usd_by_file.get(r["file_id"]))
            files.append(item)

        body = {
            "live": live,
            "pay_since": rates.get("pay_since"),
            "plan": user.plan,
            "premium": user.plan in PREMIUM_PLANS,
            "premium_multiplier": rates.get("premium_multiplier"),
            "payout_min_usd": _usd(payout_min(user.plan)),
            "visitors_30d": tot["v"] or 0,
            "taps_30d": tot["t"] or 0,
            "confirmed_usd": _usd(confirmed) if live else None,
            "pending_usd": _usd(pending) if live else None,
            "days": days,
            "files": files,
        }
        res = Response(body)
        res["Cache-Control"] = "private, no-store"
        return res
