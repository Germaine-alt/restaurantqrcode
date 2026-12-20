from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include("site_vitrine.urls")),
    path('menu/', include("client.urls")),
    path('api/', include("backend.urls")),
    path('front_admin/', include("front_admin.urls")),
    path('super_admin/', include("front_super_admin.urls")),
    path("i18n/", include("django.conf.urls.i18n")),  # fournit la vue set_language
]

# Fichiers média (images produits, logos, QR codes) : servis par Django
# en dev ET en production, sauf si SERVE_MEDIA=false (Nginx / stockage externe).
if settings.SERVE_MEDIA:
    urlpatterns += [
        re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
    ]
