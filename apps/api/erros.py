"""Formato único de erro: {"codigo", "mensagem", "detalhes"}. Nunca expõe traceback."""

from django.core.exceptions import PermissionDenied as PermissaoNegadaDjango
from django.core.exceptions import ValidationError as ErroValidacaoDjango
from django.http import Http404
from rest_framework import exceptions
from rest_framework.response import Response

_PADRAO = {
    exceptions.NotAuthenticated: ("nao_autenticado", "Autenticação necessária."),
    exceptions.AuthenticationFailed: ("nao_autenticado", "Credenciais inválidas."),
    exceptions.NotFound: ("nao_encontrado", "Recurso não encontrado."),
    exceptions.MethodNotAllowed: ("metodo_nao_permitido", "Método não permitido."),
    exceptions.NotAcceptable: ("nao_aceitavel", "Formato não suportado."),
    exceptions.UnsupportedMediaType: ("midia_nao_suportada", "Tipo de conteúdo não suportado."),
    exceptions.ParseError: ("requisicao_malformada", "Requisição malformada."),
}


def _corpo(codigo, mensagem, detalhes=None):
    return {"codigo": codigo, "mensagem": mensagem, "detalhes": detalhes}


def tratar_excecao(exc, contexto):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, PermissaoNegadaDjango):
        exc = exceptions.PermissionDenied()
    elif isinstance(exc, ErroValidacaoDjango):
        exc = exceptions.ValidationError(exc.messages)

    if not isinstance(exc, exceptions.APIException):
        return None  # erro inesperado: o Django responde 500 sem detalhes

    cabecalhos = {}
    if getattr(exc, "auth_header", None):
        cabecalhos["WWW-Authenticate"] = exc.auth_header
    if getattr(exc, "wait", None):
        cabecalhos["Retry-After"] = str(int(exc.wait) + 1)

    if isinstance(exc, exceptions.ValidationError):
        corpo = _corpo("validacao", "Dados inválidos.", exc.detail)
    elif isinstance(exc, exceptions.Throttled):
        corpo = _corpo("limite_excedido", "Muitas requisições. Tente novamente em instantes.")
    elif isinstance(exc, exceptions.PermissionDenied):
        codigo = exc.get_codes()
        if codigo == "permission_denied":  # padrão do DRF: sem motivo específico
            corpo = _corpo("proibido", "Acesso negado.")
        else:  # motivo explícito e seguro, ex.: mfa_pendente
            corpo = _corpo(codigo, str(exc.detail))
    else:
        codigo, mensagem = _PADRAO.get(type(exc), ("erro", "Não foi possível concluir."))
        corpo = _corpo(codigo, mensagem)

    return Response(corpo, status=exc.status_code, headers=cabecalhos or None)
