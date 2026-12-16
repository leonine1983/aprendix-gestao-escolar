"""OAuth 2.0 (Authorization Code + PKCE) para aplicativos móveis — ADR 010.

Reaproveita o login e o MFA do site: quem ainda não passou pelo segundo fator não chega à
tela de autorização, logo nenhum código/token nasce de uma sessão sem MFA. Só clientes
públicos (sem segredo no aplicativo), PKCE obrigatório e apenas S256.
"""

from urllib.parse import urlencode

from django.shortcuts import redirect
from django.urls import reverse
from oauth2_provider import views
from oauth2_provider.models import get_refresh_token_model
from oauth2_provider.oauth2_validators import OAuth2Validator
from oauth2_provider.settings import oauth2_settings

from apps.identidade import mfa


class RenovacaoJaConsumida(Exception):
    """Vira `400 invalid_grant` em `oauth_urls.sem_erro_de_corrida`."""

    def __init__(self, familia):
        super().__init__("refresh token revogado entre a validação e a gravação")
        self.familia = familia


class Validador(OAuth2Validator):
    """A biblioteca valida o refresh token FORA da transação que grava os novos. Entre as duas
    coisas ele pode ser revogado (outra renovação, detecção de reuso ou revogação do aplicativo)
    e ela ainda emitia uma sessão. Aqui o token é relido sob trava, na transação da gravação.
    """

    def save_bearer_token(self, token, request, *args, **kwargs):
        try:
            return super().save_bearer_token(token, request, *args, **kwargs)
        except RenovacaoJaConsumida as exc:
            # Fora da transação (já desfeita), para a revogação da cadeia não se perder.
            if oauth2_settings.REFRESH_TOKEN_REUSE_PROTECTION and exc.familia:
                get_refresh_token_model().revoke_family(exc.familia)
            raise

    def _save_bearer_token(self, token, request, *args, **kwargs):
        anterior = getattr(request, "refresh_token_instance", None)
        if request.grant_type == "refresh_token" and anterior is not None:
            atual = (
                get_refresh_token_model().objects.select_for_update().filter(pk=anterior.pk).first()
            )
            if atual is None or atual.revoked is not None:
                raise RenovacaoJaConsumida(anterior.token_family)
        return super()._save_bearer_token(token, request, *args, **kwargs)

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
