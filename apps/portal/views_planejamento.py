"""Telas de planejamento: o professor titular escreve; coordenação/gestão leem os publicados.

Regras e auditoria ficam em `apps.planejamento.services`; texto sempre escapado."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from apps.planejamento import services as sv

from .views import _data_do_texto, _inteiro, _logado

CAMPOS = ("data", "tema", "objetivos", "atividades")


def _filtro_data(texto):
    try:
        return _data_do_texto(texto) if texto.strip() else None
    except ValidationError:
        return None


def _valores(request):
    return {c: request.POST.get(c, "") for c in CAMPOS}


@_logado
@require_http_methods(["GET", "POST"])
def planos_disciplina(request, pk):
    grade, planos = sv.da_disciplina(request.user, _inteiro(pk))  # 404/403
    titular = grade.professor_id == request.user.pk
    erro, valores = None, dict.fromkeys(CAMPOS, "")
    if request.method == "POST":
        valores = _valores(request)
        try:
            p = sv.criar(
                request.user,
                grade.pk,
                valores["data"],
                valores["tema"],
                valores["objetivos"],
                valores["atividades"],
                publicar=request.POST.get("acao") == "publicar",
                request=request,
            )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        except PermissionDenied:
            erro = "Você não pode criar planos nesta disciplina."
        else:
            return redirect("portal:plano", pk=p.pk)
    return render(
        request,
        "portal/planos_disciplina.html",
        {
            "grade": grade,
            "planos": list(planos[:200]),
            "pode_criar": titular,
            "erro": erro,
            "valores": valores,
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def plano(request, pk):
    p = sv.ler(request.user, _inteiro(pk))  # 404 se não puder ver
    erro = None
    autor = p.autor_id == request.user.pk
    if request.method == "POST":
        try:
            if request.POST.get("acao") == "publicar":
                sv.publicar(request.user, p.pk, request=request)
            else:
                v = _valores(request)
                sv.editar(
                    request.user,
                    p.pk,
                    v["data"],
                    v["tema"],
                    v["objetivos"],
                    v["atividades"],
                    request=request,
                )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        except PermissionDenied:
            erro = "Você não pode alterar este plano."
        else:
            return redirect("portal:plano", pk=p.pk)
        p = sv.ler(request.user, p.pk)
    _, versoes = sv.historico(request.user, p.pk)
    return render(
        request,
        "portal/plano.html",
        {"p": p, "erro": erro, "autor": autor, "versoes": versoes},
    )


@_logado
@require_GET
def planejamento_escola(request, pk):
    escola, planos = sv.da_escola(
        request.user,
        _inteiro(pk),
        de=_filtro_data(request.GET.get("de", "")),
        ate=_filtro_data(request.GET.get("ate", "")),
    )
    return render(
        request,
        "portal/planejamento_escola.html",
        {"escola": escola, "planos": list(planos)},
    )
