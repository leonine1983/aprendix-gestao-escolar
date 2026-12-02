"""Autenticação da API.

Hoje: sessão do navegador (com CSRF em métodos de escrita), útil para testes e para o
próprio site. O passo 2 da Fase 7 acrescenta token OAuth 2.0 (Authorization Code + PKCE)
na frente desta classe (ADR 010).
"""

from rest_framework.authentication import SessionAuthentication


class SessaoApi(SessionAuthentication):
    def authenticate_header(self, request):
        # Faz o DRF responder 401 (e não 403) a quem não se autenticou.
        return 'Bearer realm="aprendix"'
