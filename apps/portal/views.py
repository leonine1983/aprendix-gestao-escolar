"""Telas do portal (templates Django, sem JavaScript inline, compatíveis com a CSP)."""

from datetime import date
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from apps.avaliacao.boletim import boletim_da_matricula, boletim_do_responsavel
from apps.avaliacao.models import SituacaoFinal
from apps.estrutura_academica.models import Turma
from apps.frequencia.models import Frequencia, Presenca
from apps.frequencia.services import exigir_pode_lancar, obter_grade, registrar_frequencia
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
    grades = []
    for g in t.grade.select_related("disciplina").order_by("disciplina__nome"):
        try:
            exigir_pode_lancar(request.user, g)
        except PermissionDenied:
            continue
        grades.append(g)
    return render(
        request, "portal/turma.html", {"turma": t, "matriculas": matriculas, "grades": grades}
    )


def _data(texto):
    try:
        return date.fromisoformat(texto)
    except (TypeError, ValueError):
        return None


@_logado
@require_http_methods(["GET", "POST"])
def frequencia(request, pk):
    """Lançamento de frequência de uma aula (a autorização e as regras são do serviço)."""
    grade = obter_grade(request.user, pk)
    exigir_pode_lancar(request.user, grade)
    dados = request.POST if request.method == "POST" else request.GET
    data = _data(dados.get("data")) or timezone.localdate()
    try:
        numero = int(dados.get("numero", 1))
    except ValueError:
        numero = 1
    matriculas = list(
        Matricula.objects.filter(turma=grade.turma, situacao="ativa")
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    erro = None
    if request.method == "POST":
        marcacoes = {m.pk: dados.get(f"m_{m.pk}", "") for m in matriculas if dados.get(f"m_{m.pk}")}
        try:
            registrar_frequencia(
                request.user, grade.pk, data, marcacoes, numero=numero, request=request
            )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?data={data.isoformat()}&numero={numero}&salvo=1")
    atuais = dict(
        Frequencia.objects.filter(
            aula__turma_disciplina=grade, aula__data=data, aula__numero=numero
        ).values_list("matricula_id", "situacao")
    )
    escolhidas = {m.pk: dados.get(f"m_{m.pk}") for m in matriculas} if erro else atuais
    linhas = [{"m": m, "valor": escolhidas.get(m.pk) or Presenca.PRESENTE} for m in matriculas]
    return render(
        request,
        "portal/frequencia.html",
        {
            "grade": grade,
            "linhas": linhas,
            "data": data,
            "numero": numero,
            "erro": erro,
            "salvo": request.method == "GET" and dados.get("salvo") == "1",
            "opcoes": Presenca.choices,
        },
    )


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
