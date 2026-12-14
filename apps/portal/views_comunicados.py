"""Telas de comunicados: equipe publica/edita/arquiva e acompanha; aluno e responsável leem
e confirmam. Regras e auditoria ficam em `apps.comunicados.services`.

Todo texto é exibido escapado (nunca como HTML)."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from apps.comunicados import services as sv
from apps.estrutura_academica.models import Turma

from .views import _inteiro, _logado


@_logado
@require_http_methods(["GET", "POST"])
def comunicados_escola(request, pk):
    escola, consulta = sv.da_escola(request.user, _inteiro(pk))  # 404 fora do escopo
    erro, valores = None, {"titulo": "", "corpo": "", "turma": ""}
    if request.method == "POST":
        valores = {k: request.POST.get(k, "") for k in valores}
        try:
            c = sv.publicar(
                request.user,
                escola.pk,
                valores["titulo"],
                valores["corpo"],
                turma_id=valores["turma"] or None,
                request=request,
            )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        except PermissionDenied:
            erro = "Você não pode publicar para este destino."
        else:
            return redirect("portal:comunicado", pk=c.pk)
    return render(
        request,
        "portal/comunicados_escola.html",
        {
            "escola": escola,
            "comunicados": list(consulta[:100]),
            "turmas": Turma.objects.filter(escola=escola).order_by("nome"),
            "erro": erro,
            "valores": valores,
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def comunicado(request, pk):
    c = sv.ler_como_equipe(request.user, pk)  # 404 fora do escopo
    erro = None
    if request.method == "POST":
        try:
            if request.POST.get("acao") == "arquivar":
                sv.arquivar(request.user, c.pk, request=request)
            else:
                sv.editar(
                    request.user,
                    c.pk,
                    request.POST.get("titulo", ""),
                    request.POST.get("corpo", ""),
                    request=request,
                )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        except PermissionDenied:
            erro = "Você não pode alterar este comunicado."
        else:
            return redirect("portal:comunicado", pk=c.pk)
        c = sv.ler_como_equipe(request.user, pk)
    contexto = {"c": c, "erro": erro, "pode_gerir": True, "versoes": [], "linhas": [], "total": 0}
    try:
        _, contexto["versoes"] = sv.historico(request.user, c.pk)
        _, contexto["linhas"], contexto["total"] = sv.acompanhamento(request.user, c.pk)
    except PermissionDenied:
        contexto["pode_gerir"] = False
    return render(request, "portal/comunicado.html", contexto)


@_logado
@require_http_methods(["GET"])
def caixa_comunicados(request):
    itens = sv.caixa_de_entrada(request.user)
    if not itens and not _recebe(request.user):
        raise Http404
    return render(request, "portal/caixa_comunicados.html", {"itens": itens})


def _recebe(usuario):
    return bool(sv.estudantes_da_conta(usuario))


@_logado
@require_POST
def confirmar_comunicado(request, pk):
    sv.confirmar_leitura(request.user, pk, request=request)  # 404 se não for destinatário
    return redirect("portal:caixa_comunicados")
