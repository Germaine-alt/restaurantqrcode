from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path,include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include("site_vitrine.urls")),
    path('menu/', include("client.urls")),
    path('api/', include("backend.urls")),
    path('front_admin/', include("front_admin.urls")),
    path('super_admin/', include("front_super_admin.urls")),
    path("i18n/", include("django.conf.urls.i18n")),  # fournit la vue set_language

]


if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)