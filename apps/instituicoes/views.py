"""Endpoints mínimos que exercitam a camada de políticas.

Provisórios: a API versionada (/api/v1/) e as telas chegam nas Fases 6 e 7.
"""

import json
from functools import wraps

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from apps.auditoria.services import registrar
from apps.identidade import mfa

from . import policies, services


def _json_login(view):
    @wraps(view)
    def interna(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"erro": "autenticação necessária"}, status=401)
        if mfa.pendente(request.user):
            return JsonResponse({"erro": "mfa_necessario"}, status=403)
        return view(request, *args, **kwargs)

    return interna


def _dados(escola):
    return {"id": escola.pk, "nome": escola.nome, "rede_id": escola.rede_id}


@_json_login
@require_GET
def lista(request):
    escolas = policies.escolas_acessiveis(request.user)
    return JsonResponse({"escolas": [_dados(e) for e in escolas]})


@_json_login
@require_GET
def detalhe(request, pk):
    try:
        escola = policies.obter_escola(request.user, pk)
    except Http404:
        return JsonResponse({"erro": "não encontrado"}, status=404)
    if policies.acesso_privilegiado(request.user, escola):
        registrar(
            "escola.consultada",
            "Escola",
            escola.pk,
            escola_id=escola.pk,
            contexto={"acesso_privilegiado": True},
            request=request,
        )
    return JsonResponse(_dados(escola))


@_json_login
@require_POST
def renomear(request, pk):
    try:
        corpo = json.loads(request.body or b"{}")
        nome = corpo.get("nome") if isinstance(corpo, dict) else None
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"erro": "JSON inválido"}, status=400)
    try:
        escola = services.renomear_escola(request.user, pk, nome, request=request)
    except Http404:
        return JsonResponse({"erro": "não encontrado"}, status=404)
    except PermissionDenied:
        return JsonResponse({"erro": "sem permissão"}, status=403)
    except ValidationError:
        return JsonResponse({"erro": "nome inválido"}, status=400)
    return JsonResponse(_dados(escola))
