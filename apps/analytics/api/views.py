from collections import defaultdict

from django.db.models import Count, Sum, Q
from django.db.models.functions import ExtractHour, ExtractWeekDay
from django.utils import timezone
from datetime import timedelta
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analytics.models import FileEvent
from apps.files.models import File


class RecordEventView(APIView):
    """
    POST /api/v1/analytics/event/

    Called by the download page frontend to record view/download/share events.
    Body: { "share_token": "<uuid>", "event_type": "view|download|share_click" }
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        share_token = request.data.get('share_token')
        event_type  = request.data.get('event_type', 'view')

        if not share_token or event_type not in FileEvent.EventType.values:
            return Response(
                {'error': {'code': 'bad_request', 'message': 'share_token and valid event_type required.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            file_obj = File.objects.get(share_token=share_token, status=File.Status.READY)
        except File.DoesNotExist:
            return Response(status=status.HTTP_204_NO_CONTENT)

        if file_obj.is_expired:
            return Response(status=status.HTTP_204_NO_CONTENT)

        # 'view' is recorded by GET /files/public/<token>/ and 'download' by the download
        # endpoint itself, server-side. Accepting them here too double-counted every
        # download (old cached frontends still post them) — so only share_click is written.
        if event_type != FileEvent.EventType.SHARE_CLICK:
            return Response(status=status.HTTP_204_NO_CONTENT)

        from apps.core.models import DeviceFingerprint
        ua_obj  = getattr(request, 'user_agent', None)
        fp_hash = getattr(request, 'fingerprint', None)
        fp_obj  = DeviceFingerprint.objects.filter(fp_hash=fp_hash).first() if fp_hash else None
        device  = (
            'bot'     if ua_obj and ua_obj.is_bot    else
            'mobile'  if ua_obj and ua_obj.is_mobile else
            'tablet'  if ua_obj and ua_obj.is_tablet else
            'desktop' if ua_obj and ua_obj.is_pc     else 'unknown'
        ) if ua_obj else 'unknown'
        from apps.core.services.geoip import lookup as _geo_lookup, classify as _geo_classify
        ip  = getattr(request, 'client_ip', None)
        geo = getattr(request, 'geo', None) or _geo_lookup(ip or '')
        cls = _geo_classify(geo)

        FileEvent.objects.create(
            file=file_obj,
            fingerprint=fp_obj,
            event_type=event_type,
            ip_address=ip,
            country_code=geo.get('country_code'),
            city=geo.get('city'),
            isp=geo.get('isp'),
            device_type=device,
            browser=str(ua_obj.browser.family) if ua_obj else None,
            os=str(ua_obj.os.family) if ua_obj else None,
            referrer=request.META.get('HTTP_REFERER', '')[:2048] or None,
            is_bot=bool(ua_obj and ua_obj.is_bot),
            is_proxy=bool(geo.get('proxy')),
            is_vpn=cls['is_vpn'],
            is_hosting=bool(geo.get('hosting')),
            connection_type=cls['connection_type'],
        )

        return Response(status=status.HTTP_204_NO_CONTENT)


class FileStatsView(APIView):
    """
    GET /api/v1/analytics/files/{file_id}/

    Returns download/view stats for a file. Owner only.
    Query params:
      ?days=7|30|90|365  (default: 30)
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, file_id):
        try:
            file_obj = File.objects.get(pk=file_id)
        except (File.DoesNotExist, ValueError):
            return Response(
                {'error': {'code': 'not_found', 'message': 'File not found.'}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if str(file_obj.owner_id) != str(request.user.pk):
            return Response(
                {'error': {'code': 'forbidden', 'message': 'Access denied.'}},
                status=status.HTTP_403_FORBIDDEN,
            )

        days_param = request.query_params.get('days', '30')
        try:
            days = int(days_param)
            if days not in (7, 30, 90, 365):
                days = 30
        except ValueError:
            days = 30

        since = timezone.now() - timedelta(days=days)
        events = FileEvent.objects.filter(file=file_obj, created_at__gte=since)

        # Aggregate counts
        counts = events.values('event_type').annotate(n=Count('id'))
        count_map = {row['event_type']: row['n'] for row in counts}

        # Unique visitors (by fingerprint)
        unique_visitors = events.filter(
            fingerprint__isnull=False
        ).values('fingerprint').distinct().count()

        # Device breakdown
        device_breakdown = (
            events.filter(event_type=FileEvent.EventType.DOWNLOAD)
            .values('device_type')
            .annotate(n=Count('id'))
        )

        # Bot ratio — one conditional aggregate instead of two COUNT queries
        bot_agg   = events.aggregate(total=Count('id'), bots=Count('id', filter=Q(is_bot=True)))
        total     = bot_agg['total']
        bot_count = bot_agg['bots']
        bot_ratio = round(bot_count / total * 100, 1) if total else 0

        # Daily downloads for chart (last `days` days)
        from django.db.models.functions import TruncDate
        daily = (
            events.filter(event_type=FileEvent.EventType.DOWNLOAD)
            .annotate(date=TruncDate('created_at'))
            .values('date')
            .annotate(n=Count('id'))
            .order_by('date')
        )

        return Response({
            'file_id':        str(file_id),
            'period_days':    days,
            'views':          count_map.get('view', 0),
            'downloads':      count_map.get('download', 0),
            'share_clicks':   count_map.get('share_click', 0),
            'unique_visitors': unique_visitors,
            'total_downloads': file_obj.download_count,
            'bot_ratio_pct':  bot_ratio,
            'device_breakdown': {
                row['device_type']: row['n'] for row in device_breakdown
            },
            'daily_downloads': [
                {'date': str(row['date']), 'count': row['n']}
                for row in daily
            ],
        })


class OverallStatsView(APIView):
    """
    GET /api/v1/analytics/overview/

    Aggregate stats across all files for the authenticated user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from django.db.models import Sum
        files = File.objects.filter(
            owner=request.user,
            status__in=(File.Status.READY, File.Status.CLAIMED),
        )

        file_count     = files.count()
        total_size     = files.aggregate(total=Sum('size'))['total'] or 0
        total_downloads = files.aggregate(total=Sum('download_count'))['total'] or 0

        since_30d = timezone.now() - timedelta(days=30)
        agg_30d = FileEvent.objects.filter(
            file__owner=request.user,
            created_at__gte=since_30d,
        ).aggregate(
            views=Count('id', filter=Q(event_type='view')),
            downloads=Count('id', filter=Q(event_type='download')),
        )
        views_30d     = agg_30d['views']
        downloads_30d = agg_30d['downloads']

        plan_cfg       = request.user.plan_config
        storage_limit  = plan_cfg['storage_limit']
        storage_used_pct = round(total_size / storage_limit * 100, 1) if storage_limit else 0

        return Response({
            'file_count':        file_count,
            'total_size':        total_size,
            'storage_limit':     storage_limit,
            'storage_used_pct':  storage_used_pct,
            'total_downloads':   total_downloads,
            'views_last_30d':    views_30d,
            'downloads_last_30d': downloads_30d,
        })


class DebugIPView(APIView):
    """
    GET /api/v1/analytics/debug-ip/ — TEMPORARY. Shows every candidate client-IP
    header the backend actually receives (through Cloudflare/Netlify/Render), the
    IP we resolved, and the ip-api result. Open it from your phone to see which
    header carries your real IP. Only exposes the caller's own request info.
    """
    authentication_classes = []
    permission_classes     = [permissions.AllowAny]

    def get(self, request):
        from apps.core.services.geoip import lookup, classify
        m = request.META
        headers = {
            'cf_connecting_ip':          m.get('HTTP_CF_CONNECTING_IP'),
            'cf_ipcountry':              m.get('HTTP_CF_IPCOUNTRY'),
            'true_client_ip':            m.get('HTTP_TRUE_CLIENT_IP'),
            'x_nf_client_connection_ip': m.get('HTTP_X_NF_CLIENT_CONNECTION_IP'),
            'x_real_ip':                 m.get('HTTP_X_REAL_IP'),
            'x_forwarded_for':           m.get('HTTP_X_FORWARDED_FOR'),
            'remote_addr':               m.get('REMOTE_ADDR'),
        }
        ip  = getattr(request, 'client_ip', None)
        geo = lookup(ip or '')
        return Response({
            'resolved_client_ip': ip,
            'headers':            headers,
            'geo':                geo,
            'classify':           classify(geo),
        })


class VisitorAnalyticsView(APIView):
    """
    GET /api/v1/analytics/visitors/

    Deep visitor analytics for pro+ users.
    Returns: overview, activity heatmap, country breakdown,
             recent visitor list with bot/proxy/VPN flags, top files.

    Query params: ?days=7|30|90  (default 30)
    """
    permission_classes = [permissions.IsAuthenticated]

    _PRO_PLANS = ('pro', 'promax')

    def get(self, request):
        if request.user.plan not in self._PRO_PLANS:
            return Response(
                {'error': {'code': 'plan_required', 'message': 'Visitor analytics require a Pro plan or higher.'}},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            days = int(request.query_params.get('days', 30))
            if days not in (7, 30, 90):
                days = 30
        except ValueError:
            days = 30

        since = timezone.now() - timedelta(days=days)
        base_qs = FileEvent.objects.filter(file__owner=request.user, created_at__gte=since)

        # ── Overview — single aggregate instead of 5 COUNT queries ──────────
        overview_agg = base_qs.aggregate(
            total_events=Count('id'),
            total_views=Count('id', filter=Q(event_type='view')),
            total_dl=Count('id', filter=Q(event_type='download')),
            bot_count=Count('id', filter=Q(is_bot=True)),
            proxy_count=Count('id', filter=Q(is_proxy=True)),
            vpn_count=Count('id', filter=Q(is_vpn=True)),
            hosting_count=Count('id', filter=Q(is_hosting=True)),
        )
        total_events = overview_agg['total_events']
        total_views  = overview_agg['total_views']
        total_dl     = overview_agg['total_dl']
        bot_count    = overview_agg['bot_count']
        proxy_count  = overview_agg['proxy_count']
        vpn_count    = overview_agg['vpn_count']
        hosting_count = overview_agg['hosting_count']

        unique_fps = base_qs.filter(
            fingerprint__isnull=False
        ).values('fingerprint').distinct().count()

        returning_fps = (
            base_qs.filter(fingerprint__isnull=False)
            .values('fingerprint')
            .annotate(n=Count('id'))
            .filter(n__gt=1)
            .count()
        )
        returning_rate = round(returning_fps / unique_fps * 100, 1) if unique_fps else 0

        # ── Activity heatmap (weekday 1-7 × hour 0-23) ───────────────────────
        heatmap_raw = (
            base_qs.filter(event_type='download')
            .annotate(weekday=ExtractWeekDay('created_at'), hour=ExtractHour('created_at'))
            .values('weekday', 'hour')
            .annotate(count=Count('id'))
        )
        heatmap = [
            {'day': row['weekday'] - 1, 'hour': row['hour'], 'count': row['count']}
            for row in heatmap_raw
        ]

        # ── Country breakdown ─────────────────────────────────────────────────
        countries_raw = (
            base_qs.filter(country_code__isnull=False)
            .exclude(country_code='')
            .values('country_code')
            .annotate(count=Count('id'))
            .order_by('-count')[:20]
        )
        countries = [{'code': r['country_code'], 'count': r['count']} for r in countries_raw]

        # ── Device breakdown ──────────────────────────────────────────────────
        devices_raw = (
            base_qs.values('device_type').annotate(count=Count('id'))
        )
        devices = {r['device_type']: r['count'] for r in devices_raw}

        # ── Recent visitors (last 50 unique fingerprints with flags) ──────────
        from apps.core.models import DeviceFingerprint
        # DISTINCT + ORDER BY created_at selects created_at too, so the same visitor came back
        # once per event and the list held far fewer than 50 people. Group per visitor instead.
        from django.db.models import Max
        recent_fp_ids = list(
            base_qs.filter(fingerprint__isnull=False)
            .values('fingerprint_id')
            .annotate(last=Max('created_at'))
            .order_by('-last')
            .values_list('fingerprint_id', flat=True)[:50]
        )
        _order = {fid: i for i, fid in enumerate(recent_fp_ids)}
        fps = sorted(DeviceFingerprint.objects.filter(pk__in=recent_fp_ids), key=lambda f: _order.get(f.pk, 99))

        # Map fingerprint → latest event's IP-intelligence (accurate ip-api data)
        # + total event count. First row per fp (ordered -created_at) is newest.
        fp_extra = {}
        for ev in base_qs.filter(fingerprint_id__in=recent_fp_ids).values(
            'fingerprint_id', 'country_code', 'city', 'isp', 'connection_type',
            'is_vpn', 'is_proxy', 'is_bot', 'created_at',
        ).order_by('-created_at'):
            fid = str(ev['fingerprint_id'])
            if fid not in fp_extra:
                fp_extra[fid] = {
                    'country': ev['country_code'], 'city': ev['city'], 'isp': ev['isp'],
                    'connection_type': ev['connection_type'],
                    'is_vpn': bool(ev['is_vpn']), 'is_proxy': bool(ev['is_proxy']),
                    'is_bot': bool(ev['is_bot']), 'event_count': 0,
                }
            fp_extra[fid]['event_count'] += 1

        recent_visitors = []
        for fp in fps:
            extra = fp_extra.get(str(fp.pk), {})
            signals = []
            if extra.get('is_bot'):     signals.append('bot')
            if extra.get('is_vpn'):     signals.append('vpn')
            elif extra.get('is_proxy'): signals.append('proxy')
            if fp.risk_score >= 60:     signals.append('high_risk')
            recent_visitors.append({
                'visitor_id':   str(fp.visitor_id),
                'is_returning': fp.seen_count > 1,
                'is_bot':       bool(extra.get('is_bot')),
                'is_proxy':     bool(extra.get('is_proxy')),
                'is_vpn':       bool(extra.get('is_vpn')),
                'connection_type': extra.get('connection_type'),
                'isp':          extra.get('isp'),
                'risk_score':   fp.risk_score,
                'device':       fp.ua_device,
                'browser':      fp.ua_browser,
                'os':           fp.ua_os,
                'country_code': extra.get('country'),
                'city':         extra.get('city'),
                'event_count':  extra.get('event_count', 0),
                'last_seen':    fp.last_seen_at.isoformat(),
                'signals':      signals,
            })

        # ── Top files ─────────────────────────────────────────────────────────
        top_files_raw = (
            base_qs.filter(event_type='download')
            .values('file_id', 'file__original_name')
            .annotate(downloads=Count('id'))
            .order_by('-downloads')[:10]
        )
        top_files = [
            {'id': str(r['file_id']), 'name': r['file__original_name'], 'downloads': r['downloads']}
            for r in top_files_raw
        ]

        # ── Connection type breakdown (residential/mobile/datacenter/vpn/proxy) ─
        conn_raw = (
            base_qs.filter(connection_type__isnull=False).exclude(connection_type='')
            .values('connection_type').annotate(count=Count('id')).order_by('-count')
        )
        connections = {r['connection_type']: r['count'] for r in conn_raw}

        # ── Top ISPs / networks ────────────────────────────────────────────────
        isps_raw = (
            base_qs.filter(isp__isnull=False).exclude(isp='')
            .values('isp').annotate(count=Count('id')).order_by('-count')[:10]
        )
        top_isps = [{'isp': r['isp'], 'count': r['count']} for r in isps_raw]

        def _pct(n):
            return round(n / total_events * 100, 1) if total_events else 0

        # an event can be bot AND proxy — subtracting both counts it twice; count clean rows directly
        clean_count = base_qs.filter(is_bot=False, is_proxy=False, is_vpn=False, is_hosting=False).count()

        return Response({
            'period_days': days,
            'overview': {
                'total_views':       total_views,
                'total_downloads':   total_dl,
                'unique_visitors':   unique_fps,
                'returning_visitors': returning_fps,
                'returning_rate_pct': returning_rate,
                'bot_count':         bot_count,
                'bot_pct':           _pct(bot_count),
                'proxy_count':       proxy_count,
                'proxy_pct':         _pct(proxy_count),
                'vpn_count':         vpn_count,
                'vpn_pct':           _pct(vpn_count),
                'hosting_count':     hosting_count,
                'clean_count':       clean_count,
                'clean_pct':         _pct(clean_count),
            },
            'heatmap':         heatmap,
            'countries':       countries,
            'devices':         devices,
            'connections':     connections,
            'top_isps':        top_isps,
            'recent_visitors': recent_visitors,
            'top_files':       top_files,
        })
