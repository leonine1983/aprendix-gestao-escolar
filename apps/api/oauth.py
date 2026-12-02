"""OAuth 2.0 (Authorization Code + PKCE) para aplicativos móveis — ADR 010.

Reaproveita o login e o MFA do site: quem ainda não passou pelo segundo fator não chega à
tela de autorização, logo nenhum código/token nasce de uma sessão sem MFA. Só clientes
públicos (sem segredo no aplicativo), PKCE obrigatório e apenas S256.
"""

from urllib.parse import urlencode

from django.shortcuts import redirect
from django.urls import reverse
from oauth2_provider import views
from oauth2_provider.oauth2_validators import OAuth2Validator

from apps.identidade import mfa


class Validador(OAuth2Validator):
    def validate_refresh_token(self, refresh_token, client, request, *args, **kwargs):
        if not super().validate_refresh_token(refresh_token, client, request, *args, **kwargs):
            return False
        usuario = request.user
        if not usuario.is_active:
            return False
        # Quem passou a exigir MFA depois de receber o token (novo papel administrativo)
        # e ainda não tem dispositivo precisa entrar de novo, onde o cadastro é forçado.
        return not (mfa.exige_mfa(usuario) and not mfa.tem_dispositivo(usuario))


class AutorizarView(views.AuthorizationView):
    template_name = "api/autorizar.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and mfa.pendente(request.user):
            destino = urlencode({"next": request.get_full_path()})
            return redirect(f"{reverse('identidade:mfa')}?{destino}")
        return super().dispatch(request, *args, **kwargs)
