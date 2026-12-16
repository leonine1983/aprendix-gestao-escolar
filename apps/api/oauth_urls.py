"""Só os três endpoints necessários; o resto do django-oauth-toolkit (introspecção,
dispositivo, registro dinâmico, telas de aplicativos) fica de fora de propósito."""

import logging
from functools import wraps

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.http import JsonResponse
from django.urls import path
from oauth2_provider import views

from .limite import limitado
from .oauth import AutorizarView, RenovacaoJaConsumida

app_name = "oauth2_provider"

registro = logging.getLogger(__name__)


def sem_erro_de_corrida(view):
    """Duas renovações simultâneas do MESMO refresh token: a primeira rotaciona e apaga o
    token de acesso antigo; a segunda, dentro do django-oauth-toolkit, tropeça num registro que
    sumiu e vira erro 500. Aqui isso vira a resposta correta do RFC 6749 (400 invalid_grant).
    Só entram "registro sumiu/duplicado" e a recusa do `Validador` (token revogado antes de
    gravar); qualquer outra exceção continua sendo erro.
    """

    @wraps(view)
    def envolvida(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except (ObjectDoesNotExist, IntegrityError, RenovacaoJaConsumida):
            registro.info("Renovação concorrente do mesmo token recusada.")
            resposta = JsonResponse(
                {
                    "error": "invalid_grant",
                    "error_description": "O token já foi usado ou foi revogado.",
                },
                status=400,
            )
            resposta["Cache-Control"] = "no-store"
            resposta["Pragma"] = "no-cache"
            return resposta

    return envolvida


urlpatterns = [
    path("authorize/", AutorizarView.as_view(), name="authorize"),
    path(
        "token/",
        limitado(sem_erro_de_corrida(views.TokenView.as_view()), "token"),
        name="token",
    ),
    path(
        "revoke_token/", limitado(views.RevokeTokenView.as_view(), "revogacao"), name="revoke-token"
    ),
]
