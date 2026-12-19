import os

from django.contrib import admin
from django.urls import path, include, re_path
from django.shortcuts import redirect
from django.conf import settings
from django.views.static import serve as serve_media

from .health import healthz


urlpatterns = [
    path('admin-panal/', admin.site.urls),  # Admin panel URL
    path('hostel/', include('hostel.urls')),  # Include URLs from the hostel app
    path('healthz/', healthz, name='healthz'),  # Railway health check: DB reachable + migrated
    path('', lambda request: redirect('login')),  # Redirect to login page if the root URL is accessed
    path('select2/', include('django_select2.urls')),
]

# Uploaded files (profile photos, payment slips, ...) live in MEDIA_ROOT on the local disk
# unless Cloudinary is configured. Django's static() helper only serves them when
# DEBUG=True, which made every uploaded photo show as a broken image whenever the
# server ran with DEBUG off (the default when .env is missing). Serve them here whenever
# local file storage is in use (on Railway: the Volume at MEDIA_ROOT); with CLOUDINARY_URL set, Cloudinary serves them.
# Set SERVE_MEDIA=False to switch this off (e.g. behind nginx in production).
_serve_media_locally = (
    not getattr(settings, "USE_CLOUDINARY", False)
    and getattr(settings, "SERVE_MEDIA", True)
)
if _serve_media_locally:
    urlpatterns += [
        re_path(r'^%s(?P<path>.*)$' % settings.MEDIA_URL.lstrip('/'), serve_media,
                {'document_root': settings.MEDIA_ROOT}),
    ]
