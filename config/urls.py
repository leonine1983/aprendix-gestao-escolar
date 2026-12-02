from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from . import health

urlpatterns = [
    path("", include("apps.identidade.urls")),
    path("", include("apps.portal.urls")),
    path("api/", include("apps.api.urls")),
    path("escolas/", include("apps.instituicoes.urls")),
    path("saude/", health.vivo, name="saude-vivo"),
    path("saude/pronto/", health.pronto, name="saude-pronto"),
    path(settings.ADMIN_URL, admin.site.urls),
]
