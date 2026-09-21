from django.urls import path
from .api.views import RecordEventView, FileStatsView, OverallStatsView, VisitorAnalyticsView, DebugIPView

urlpatterns = [
    path('event/',               RecordEventView.as_view(),      name='analytics-event'),
    path('debug-ip/',            DebugIPView.as_view(),          name='analytics-debug-ip'),
    path('overview/',            OverallStatsView.as_view(),     name='analytics-overview'),
    path('visitors/',            VisitorAnalyticsView.as_view(), name='analytics-visitors'),
    path('files/<uuid:file_id>/', FileStatsView.as_view(),      name='analytics-file-stats'),
]
