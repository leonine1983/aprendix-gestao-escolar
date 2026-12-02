"""Autenticação da API.

Aplicativos: token OAuth 2.0 de curta duração (Authorization Code + PKCE, ADR 010).
Navegador: sessão (com CSRF em métodos de escrita), útil para testes e para o próprio site.
"""

from oauth2_provider.contrib.rest_framework import OAuth2Authentication
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed


class TokenOAuth(OAuth2Authentication):
    """Token Bearer emitido por `apps.api.oauth`; 401 traz `WWW-Authenticate: Bearer`."""

    def authenticate(self, request):
        resultado = super().authenticate(request)
        if resultado is not None:
            usuario, _token = resultado
            if not usuario.is_active:
                raise AuthenticationFailed("Conta inativa.")
            # As políticas exigem MFA verificado (falha fechada). Com token, o segundo fator
            # foi exigido na tela de autorização que o emitiu; aqui o usuário é marcado
            # como verificado. Quem passou a exigir MFA depois é barrado no refresh.
            usuario.is_verified = lambda: True
        return resultado


class SessaoApi(SessionAuthentication):
    def authenticate_header(self, request):
        # Faz o DRF responder 401 (e não 403) a quem não se autenticou.
        return 'Bearer realm="aprendix"'
