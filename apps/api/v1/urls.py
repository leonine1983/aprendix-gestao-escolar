from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from apps.api.permissions import AutenticadoComMfa

from . import views

app_name = "v1"

urlpatterns = [
    path("saude/", views.Saude.as_view(), name="saude"),
    path("perfil/", views.Perfil.as_view(), name="perfil"),
    path(
        "esquema/",
        SpectacularAPIView.as_view(permission_classes=[AutenticadoComMfa]),
        name="esquema",
    ),
]
