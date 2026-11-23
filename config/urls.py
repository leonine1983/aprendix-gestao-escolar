from django.conf import settings
from django.contrib import admin
from django.urls import path

from . import health

urlpatterns = [
    path("saude/", health.vivo, name="saude-vivo"),
    path("saude/pronto/", health.pronto, name="saude-pronto"),
    path(settings.ADMIN_URL, admin.site.urls),
]
