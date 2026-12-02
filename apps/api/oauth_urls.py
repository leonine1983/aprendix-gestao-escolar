"""Só os três endpoints necessários; o resto do django-oauth-toolkit (introspecção,
dispositivo, registro dinâmico, telas de aplicativos) fica de fora de propósito."""

from django.urls import path
from oauth2_provider import views

from .oauth import AutorizarView

app_name = "oauth2_provider"

urlpatterns = [
    path("authorize/", AutorizarView.as_view(), name="authorize"),
    path("token/", views.TokenView.as_view(), name="token"),
    path("revoke_token/", views.RevokeTokenView.as_view(), name="revoke-token"),
]
