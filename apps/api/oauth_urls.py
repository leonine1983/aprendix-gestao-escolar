"""Só os três endpoints necessários; o resto do django-oauth-toolkit (introspecção,
dispositivo, registro dinâmico, telas de aplicativos) fica de fora de propósito."""

from django.urls import path
from oauth2_provider import views

from .limite import limitado
from .oauth import AutorizarView

app_name = "oauth2_provider"

urlpatterns = [
    path("authorize/", AutorizarView.as_view(), name="authorize"),
    path("token/", limitado(views.TokenView.as_view(), "token"), name="token"),
    path(
        "revoke_token/", limitado(views.RevokeTokenView.as_view(), "revogacao"), name="revoke-token"
    ),
]
