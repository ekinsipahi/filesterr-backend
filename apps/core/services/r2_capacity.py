"""
R2 free-tier capacity guard.

Tracks monthly upload ops (Class A) and total storage against the R2 free
tier + any budget unlocked by paying users.  When the combined ceiling is
reached, free / anonymous uploads are blocked so we never get a surprise
Cloudflare bill.

Free tier (monthly):
  Storage  : 10 GB-month
  Class A  : 1 000 000 ops   (PutObject / upload)
  Class B  : 10 000 000 ops  (GetObject / download)  — not tracked here

Budget expansion:
  Each paid subscription contributes a fraction of its MRR to the R2 budget.
  MRR_TO_R2_RATIO = 0.40 means we're willing to spend 40 % of MRR on R2.
  Remaining 60 % covers other costs (server, bandwidth, etc.).

Safety buffer: BUFFER = 0.88 — we stop at 88 % of the ceiling so rounding
and concurrency bursts never push us over.
"""
import logging
from datetime import date

from django.core.cache import cache
from django.db.models import F, Q, Sum

logger = logging.getLogger(__name__)

# ── R2 free tier ──────────────────────────────────────────────────────────────
_FREE_STORAGE_GB   = 10
_FREE_CLASS_A_OPS  = 1_000_000

# ── R2 paid rates (USD) ───────────────────────────────────────────────────────
_R2_USD_PER_GB     = 0.015          # per GB-month
_R2_USD_PER_M_OPS  = 4.50           # per million Class A ops

# ── Budget parameters ─────────────────────────────────────────────────────────
_MRR_TO_R2_RATIO   = 0.40           # 40 % of MRR allocated to R2
_BUFFER            = 0.88           # stop at 88 % of ceiling

# ── Plan prices (monthly USD) ─────────────────────────────────────────────────
_PLAN_PRICES = {
    'premium': 4.99,
    'pro':     9.99,
    'promax':  19.99,
}

# ── Cache keys ────────────────────────────────────────────────────────────────
_BUDGET_CACHE_TTL  = 3600           # recompute budget hourly


def _month_key() -> str:
    d = date.today()
    return f'{d.year}-{d.month:02d}'


def increment_upload_counter() -> int:
    """Call once per successful upload. Returns new counter value.

    Uses DB atomic F() update — correct across multiple workers and restarts.
    """
    key = _month_key()
    try:
        from apps.core.models import R2OpsCounter
        R2OpsCounter.objects.get_or_create(year_month=key, defaults={'ops': 0})
        R2OpsCounter.objects.filter(year_month=key).update(ops=F('ops') + 1)
        return R2OpsCounter.objects.get(year_month=key).ops
    except Exception:
        logger.exception('R2 ops counter DB update failed — returning 0')
        return 0


def _get_monthly_uploads() -> int:
    key = _month_key()
    try:
        from apps.core.models import R2OpsCounter
        val = R2OpsCounter.objects.filter(year_month=key).values_list('ops', flat=True).first()
        return int(val or 0)
    except Exception:
        return 0


def _get_storage_gb() -> float:
    """Sum of active file sizes in GB, EXCLUDING comp/unlimited accounts.

    Comp accounts (premium+ with no expiry — e.g. the admin) are invisible to
    the capacity guard: their storage must not eat into the free-tier ceiling or
    block free users. Matches their exclusion from _get_monthly_mrr.
    """
    try:
        from apps.files.models import File
        from apps.users.models import User
        # Exclude comp/unlimited accounts (premium+ with no expiry) AND any
        # admin/staff account — the admin's own uploads must never count toward
        # the free/anon ceiling, whatever their plan_expires_at is.
        comp_ids = User.objects.filter(
            Q(plan__in=list(_PLAN_PRICES), plan_expires_at__isnull=True) | Q(is_staff=True)
        ).values_list('id', flat=True)
        total = (
            File.objects
            .filter(status__in=('ready', 'claimed'))
            .exclude(owner_id__in=comp_ids)
            .aggregate(s=Sum('size'))['s'] or 0
        )
        return total / (1024 ** 3)
    except Exception:
        return 0.0


def _get_monthly_mrr() -> float:
    """Sum of monthly plan prices for currently-active PAYING subscribers.
    Cached 1 h.

    Excludes comp / unlimited grants (plan_expires_at IS NULL) and lapsed subs,
    so giving someone free forever-premium never inflates the R2 budget ceiling.
    Only real, paying, in-period subscriptions expand capacity.
    """
    cache_key = 'r2:mrr'
    cached = cache.get(cache_key)
    if cached is not None:
        return float(cached)
    try:
        from django.utils import timezone
        from apps.users.models import User
        users = User.objects.filter(
            plan__in=list(_PLAN_PRICES),
            plan_expires_at__isnull=False,        # comp/unlimited grants don't count
            plan_expires_at__gt=timezone.now(),   # only currently-active subscriptions
        ).exclude(is_staff=True).values_list('plan', flat=True)   # admins don't count
        mrr = sum(_PLAN_PRICES.get(p, 0) for p in users)
        cache.set(cache_key, mrr, timeout=_BUDGET_CACHE_TTL)
        return mrr
    except Exception:
        return 0.0


def _compute_ceiling() -> dict:
    """
    The free/anon ceiling is the R2 FREE TIER only. Premium subscriptions do NOT
    raise it: paying users bypass this guard and fund their own storage, so a
    growing paid base can never let free/anon uploads balloon the Cloudflare bill.
    (MRR-based budget expansion was intentionally removed.)
      { 'storage_gb': float, 'class_a_ops': int }
    """
    storage_ceil = _FREE_STORAGE_GB  * _BUFFER
    ops_ceil     = _FREE_CLASS_A_OPS * _BUFFER
    return {'storage_gb': storage_ceil, 'class_a_ops': int(ops_ceil)}


def is_upload_allowed() -> bool:
    """
    Returns True if a free/anonymous upload can proceed.
    Premium+ uploads bypass this check entirely (called from view).
    """
    try:
        ceiling      = _compute_ceiling()
        storage_gb   = _get_storage_gb()
        monthly_ops  = _get_monthly_uploads()

        if storage_gb >= ceiling['storage_gb']:
            logger.info(
                'R2 capacity: storage %.2f GB >= ceiling %.2f GB — blocking free upload',
                storage_gb, ceiling['storage_gb'],
            )
            return False

        if monthly_ops >= ceiling['class_a_ops']:
            logger.info(
                'R2 capacity: ops %d >= ceiling %d — blocking free upload',
                monthly_ops, ceiling['class_a_ops'],
            )
            return False

        return True
    except Exception:
        logger.exception('R2 capacity check failed — allowing upload as safe fallback')
        return True  # fail open: never block uploads due to our own bug
