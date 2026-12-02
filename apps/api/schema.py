"""Descreve no OpenAPI os esquemas de autenticação da API."""

from drf_spectacular.extensions import OpenApiAuthenticationExtension


class SessaoApiExtensao(OpenApiAuthenticationExtension):
    target_class = "apps.api.autenticacao.SessaoApi"
    name = "sessao"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "cookie",
            "name": "sessionid",
            "description": (
                "Sessão do navegador (com MFA verificado). Escrita exige o cabeçalho X-CSRFToken."
            ),
        }
