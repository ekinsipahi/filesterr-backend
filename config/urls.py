from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.views.static import serve

urlpatterns = [
    re_path(r'^static/(?P<path>.*)$', serve, {'document_root': settings.STATIC_ROOT}),

    path('admin/',            admin.site.urls),
    path('api/v1/auth/',      include('apps.users.urls')),
    path('api/v1/files/',     include('apps.files.urls')),
    path('api/v1/analytics/', include('apps.analytics.urls')),
    path('api/v1/visitor/',   include('apps.core.urls')),
    path('api/v1/cron/',      include('apps.core.cron_urls')),
    path('api/v1/ads/',       include('apps.ads.urls')),
    path('api/v1/payments/',  include('apps.payments.urls')),
]

if settings.DEBUG:
    try:
        import debug_toolbar
        from django.conf.urls.static import static
        urlpatterns += [path('__debug__/', include(debug_toolbar.urls))]
        urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    except ImportError:
        pass
