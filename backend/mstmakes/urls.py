from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.core.file_views import local_file_view

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/", include("apps.catalog.urls")),
    path("api/v1/", include("apps.production.urls")),
    path("api/v1/", include("apps.inventory.urls")),
    path("api/v1/", include("apps.sales.urls")),
    path("api/v1/", include("apps.fulfilment.urls")),
    path("api/v1/", include("apps.store.urls")),
    path("api/v1/", include("apps.honeycomb.urls")),
    # Local storage links (no S3 bucket): the signed token in the link is the permission.
    path(f"{settings.MEDIA_URL.strip('/')}/<path:key>", local_file_view, name="local-file"),
]
