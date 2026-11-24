"""Admin do Django que só abre para sessões com MFA verificado."""

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode

from . import mfa


class AdminSiteMfa(admin.AdminSite):
    def has_permission(self, request):
        return super().has_permission(request) and mfa.verificado(request.user)

    def login(self, request, extra_context=None):
        # Todo login passa pela tela única de login, que cuida do limite de tentativas
        # e do MFA. O formulário de login próprio do admin não faz nenhum dos dois.
        destino = request.GET.get("next", "")
        if not url_has_allowed_host_and_scheme(
            destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            destino = reverse("admin:index", current_app=self.name)
        usuario = request.user
        if not usuario.is_authenticated:
            return redirect(f"{reverse('identidade:entrar')}?{urlencode({'next': destino})}")
        if not (usuario.is_active and usuario.is_staff):
            raise PermissionDenied  # evita laço de redirecionamento
        return redirect(f"{reverse('identidade:mfa')}?{urlencode({'next': destino})}")
