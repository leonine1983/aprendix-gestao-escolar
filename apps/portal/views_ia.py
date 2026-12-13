"""Telas do Aprendix IA: pedir, revisar e (administrador da rede) ligar ou desligar.

Regras ficam em `apps.ia.services`; aqui só traduzimos formulário e erro. O texto gerado é
sempre exibido escapado (nunca como HTML) e nunca é aplicado a nada automaticamente.
"""

from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.ia import plataforma
from apps.ia.models import Tipo
from apps.ia.services import (
    IAIndisponivel,
    configuracao_da_rede_ia,
    configurar_ia,
    minhas_sugestoes,
    revisar,
    situacao_da_ia,
    solicitar,
)

from .views import _inteiro, _logado, _rede_administrada


@_logado
@require_http_methods(["GET", "POST"])
def ia(request, pk):
    escola, habilitada, tipos = situacao_da_ia(request.user, _inteiro(pk))  # 404/403
    erro, valores = None, {"tipo": "", "pedido": ""}
    if request.method == "POST":
        acao = request.POST.get("acao", "")
        try:
            if acao == "solicitar":
                valores = {
                    "tipo": request.POST.get("tipo", ""),
                    "pedido": request.POST.get("pedido", ""),
                }
                solicitar(
                    request.user, escola.pk, valores["tipo"], valores["pedido"], request=request
                )
            elif acao in ("aceitar", "editar", "rejeitar"):
                revisar(
                    request.user,
                    _inteiro(request.POST.get("sugestao")),
                    acao,
                    request.POST.get("texto_final"),
                    request=request,
                )
            else:
                raise ValidationError("Ação desconhecida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        except IAIndisponivel as exc:
            erro = str(exc)
        else:
            return redirect(f"{request.path}?salvo=1")
    return render(
        request,
        "portal/ia.html",
        {
            "escola": escola,
            "habilitada": habilitada,
            "tipos": tipos,
            "sugestoes": minhas_sugestoes(request.user, escola.pk),
            "erro": erro,
            "v": valores,
            "salvo": request.GET.get("salvo") == "1",
            "pede_texto": Tipo.RESUMO_INDICADORES.value,
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def ia_rede(request, pk):
    rede = _rede_administrada(request, pk)
    erro = None
    if request.method == "POST":
        limite = request.POST.get("limite_diario", "").strip()
        try:
            configurar_ia(
                request.user,
                rede.pk,
                habilitada="habilitada" in request.POST,
                limite_diario=int(limite) if limite else None,
                request=request,
            )
        except ValueError:
            erro = "O limite diário deve ser um número inteiro."
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    return render(
        request,
        "portal/ia_rede.html",
        {
            "rede": rede,
            "conf": configuracao_da_rede_ia(rede.pk),
            "erro": erro,
            "salvo": request.GET.get("salvo") == "1",
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def plataforma_ia(request):
    """Painel da plataforma (superusuário + MFA): provedor, modelo, plano, chave e teste."""
    ctx = plataforma.situacao(request.user)  # 404 para quem não é superusuário
    erro = aviso = None
    if request.method == "POST":
        acao = request.POST.get("acao", "salvar")
        try:
            if acao == "testar":
                ok, aviso = plataforma.testar(request.user, request=request)
                if not ok:
                    erro, aviso = aviso, None
            else:
                p = request.POST
                plataforma.salvar(
                    request.user,
                    habilitada="habilitada" in p,
                    provedor=p.get("provedor", ""),
                    modelo=p.get("modelo", ""),
                    plano=p.get("plano", ""),
                    aceita_gratuito="aceita_gratuito" in p,
                    nova_chave=p.get("chave", ""),
                    remover_chave="remover_chave" in p,
                    request=request,
                )
                return redirect(f"{request.path}?salvo=1")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        ctx = plataforma.situacao(request.user)
    return render(
        request,
        "portal/plataforma_ia.html",
        {**ctx, "erro": erro, "aviso": aviso, "salvo": request.GET.get("salvo") == "1"},
    )
