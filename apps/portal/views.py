"""Telas do portal (templates Django, sem JavaScript inline, compatíveis com a CSP)."""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from apps.avaliacao.boletim import boletim_da_matricula, boletim_do_responsavel
from apps.avaliacao.models import SituacaoFinal
from apps.estrutura_academica.models import Turma
from apps.identidade import mfa
from apps.instituicoes import policies
from apps.matriculas.models import Matricula

from . import acesso


def _logado(view):
    @wraps(view)
    def interna(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if mfa.pendente(request.user):
            return redirect("identidade:mfa")
        return view(request, *args, **kwargs)

    return interna


ROTULOS_DISCIPLINA = {
    "sem_notas": "Sem notas",
    "aprovado": "Aprovado",
    "aprovado_recuperacao": "Aprovado na recuperação",
    "aprovado_conselho": "Aprovado pelo conselho",
    "abaixo_da_media": "Abaixo da média",
    "reprovado_recuperacao": "Reprovado na recuperação",
    "reprovado_faltas": "Reprovado por faltas",
}


def _linhas(b):
    """Alinha as notas de cada disciplina com a ordem dos períodos (o template não indexa dict)."""
    for d in b["disciplinas"]:
        d["rotulo"] = ROTULOS_DISCIPLINA.get(d["resultado"], d["resultado"])
        d["colunas"] = [d["notas_por_periodo"].get(p["ordem"]) for p in b["periodos"]]
    final = b["resultado_final"]
    if final:
        final["rotulo"] = SituacaoFinal(final["situacao"]).label
    return b


@_logado
@require_GET
def painel(request):
    return render(
        request,
        "portal/painel.html",
        {
            "turmas": acesso.turmas_da_equipe(request.user),
            "filhos": acesso.matriculas_do_responsavel(request.user),
        },
    )


@_logado
@require_GET
def turma(request, pk):
    try:
        t = Turma.objects.select_related("escola", "ano_letivo").get(
            pk=int(pk), escola__in=policies.escolas_acessiveis(request.user)
        )
    except (Turma.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    if t not in acesso.turmas_da_equipe(request.user):
        raise Http404
    matriculas = (
        Matricula.objects.filter(turma=t)
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    return render(request, "portal/turma.html", {"turma": t, "matriculas": matriculas})


@_logado
@require_GET
def boletim(request, pk):
    return render(
        request, "portal/boletim.html", {"b": _linhas(boletim_da_matricula(request.user, pk))}
    )


@_logado
@require_GET
def boletim_responsavel(request, pk):
    return render(
        request,
        "portal/boletim.html",
        {"b": _linhas(boletim_do_responsavel(request.user, pk)), "externo": True},
    )
