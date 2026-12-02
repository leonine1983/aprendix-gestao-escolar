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


class TokenOAuthExtensao(OpenApiAuthenticationExtension):
    target_class = "apps.api.autenticacao.TokenOAuth"
    name = "oauth2"

    def get_security_requirement(self, auto_schema):
        escopo = getattr(auto_schema.view, "escopo_oauth", None)
        return {self.name: [escopo] if escopo else []}

    def get_security_definition(self, auto_schema):
        return {
            "type": "oauth2",
            "flows": {
                "authorizationCode": {
                    "authorizationUrl": "/api/oauth/authorize/",
                    "tokenUrl": "/api/oauth/token/",
                    "refreshUrl": "/api/oauth/token/",
                    "scopes": {
                        "perfil": "Ver nome, e-mail e vínculos escolares.",
                        "professor": "Atuar como professor(a).",
                        "responsavel": "Acompanhar estudantes sob sua responsabilidade.",
                    },
                }
            },
            "description": "Authorization Code com PKCE (S256), cliente público.",
        }
