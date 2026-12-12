"""Etapa G: dados do boletim e relatório da turma (leitura, com escopo).

Só monta dados: não grava nada e não decide nada. Cada indicador do relatório declara
definição, fórmula, origem e período, para não apresentar estimativa como fato.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.http import Http404

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import PeriodoLetivo, Turma
from apps.instituicoes import policies
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.policies import estudantes_do_responsavel

from .configuracao import configuracao_da_rede
from .models import EstadoFechamento, FechamentoPeriodo, ResultadoFinal
from .services import calcular_resultado, calcular_resultados_da_grade

DUAS_CASAS = Decimal("0.01")


def _periodos(matricula):
    return [
        {"ordem": p.ordem, "nome": p.nome}
        for p in PeriodoLetivo.objects.filter(ano_letivo_id=matricula.ano_letivo_id).order_by(
            "ordem"
        )
    ]


def _disciplinas(matricula):
    saida = []
    for grade in matricula.turma.grade.select_related("disciplina").order_by("disciplina__nome"):
        calc = calcular_resultado(matricula, grade)
        notas = {
            n.periodo.ordem: n.valor
            for n in matricula.notas.filter(turma_disciplina=grade).select_related("periodo")
        }
        saida.append(
            {
                "disciplina": grade.disciplina.nome,
                "notas_por_periodo": notas,
                "media_final": calc["media_final"],
                "resultado": calc["resultado"],
                "faltas": calc["faltas"],
                "explicacao": calc["explicacao"],
            }
        )
    return saida


def _final(matricula):
    rf = ResultadoFinal.objects.filter(matricula=matricula).first()
    return None if rf is None else {"situacao": rf.situacao, "explicacao": rf.explicacao}


def _dados_comuns(matricula):
    return {
        "matricula_id": matricula.pk,
        "estudante": matricula.estudante.nome_completo,
        "turma": matricula.turma.nome,
        "ano_letivo": matricula.ano_letivo.ano,
        "situacao_matricula": matricula.situacao,
        "periodos": _periodos(matricula),
        "disciplinas": _disciplinas(matricula),
        "resultado_final": _final(matricula),
    }


def boletim_da_matricula(usuario, matricula_id, *, request=None):
    """Boletim completo para a equipe da escola (administração e professor da turma).

    Inclui conceitos, pareceres e desenvolvimento. Fora do escopo ou sem relação: 404.
    """
    from .registros import _matricula, _professor_da_turma, registros_da_matricula

    matricula = _matricula(usuario, matricula_id)
    papeis = policies.papeis_na_escola(usuario, matricula.turma.escola)
    if not (papeis & policies.PAPEIS_SECRETARIA or _professor_da_turma(usuario, matricula.turma)):
        raise Http404
    dados = _dados_comuns(matricula)
    dados["registros"] = registros_da_matricula(usuario, matricula.pk)
    _auditar_leitura(usuario, matricula, "equipe", request)
    return dados


def boletim_do_responsavel(usuario, matricula_id, *, request=None):
    """Boletim para o responsável com vínculo vigente: notas, faltas e resultado.

    O parecer geral do período só aparece se a rede habilitou
    (`parecer_visivel_ao_responsavel`) e o período está fechado para a turma. Desenvolvimento
    por campo e pareceres por disciplina continuam restritos à equipe.
    """
    try:
        matricula = Matricula.objects.select_related(
            "turma__escola", "ano_letivo", "estudante"
        ).get(pk=int(matricula_id), estudante__in=estudantes_do_responsavel(usuario))
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    dados = _dados_comuns(matricula)
    dados["pareceres"] = _pareceres_visiveis(matricula)
    _auditar_leitura(usuario, matricula, "responsavel", request)
    return dados


def boletim_do_aluno(usuario, matricula_id, *, request=None):
    """Boletim do próprio aluno: notas, faltas e resultado. Sem pareceres (decisão: o texto
    descritivo é da equipe e, se a rede quiser, do responsável)."""
    from apps.estudantes.policies import estudantes_do_aluno

    try:
        matricula = Matricula.objects.select_related(
            "turma__escola", "ano_letivo", "estudante"
        ).get(pk=int(matricula_id), estudante__in=estudantes_do_aluno(usuario))
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    dados = _dados_comuns(matricula)
    dados["pareceres"] = []
    _auditar_leitura(usuario, matricula, "aluno", request)
    return dados


def _auditar_leitura(usuario, matricula, perfil, request):
    """Trilha de acesso a dado de estudante (LGPD): quem leu, qual matrícula, em qual perfil.

    Grava só ids e o perfil; nunca nome, notas ou pareceres.
    """
    registrar(
        "boletim.consultado",
        "Matricula",
        matricula.pk,
        usuario=usuario,
        escola_id=matricula.turma.escola_id,
        contexto={"perfil": perfil, "estudante_id": matricula.estudante_id},
        request=request,
    )


def _pareceres_visiveis(matricula):
    if not configuracao_da_rede(matricula.turma.escola.rede_id).parecer_visivel_ao_responsavel:
        return []
    fechados = FechamentoPeriodo.objects.filter(
        turma=matricula.turma, estado=EstadoFechamento.FECHADO
    ).values_list("periodo_id", flat=True)
    return [
        {"periodo": p.periodo.nome, "ordem": p.periodo.ordem, "texto": p.texto}
        for p in matricula.pareceres.filter(
            turma_disciplina__isnull=True, periodo_id__in=list(fechados)
        )
        .select_related("periodo")
        .order_by("periodo__ordem")
    ]


def _media(valores):
    if not valores:
        return None
    return (sum(valores) / len(valores)).quantize(DUAS_CASAS, rounding=ROUND_HALF_UP)


def relatorio_da_turma(usuario, turma_id):
    """Indicadores da turma para a gestão (gestor/administração da escola; senão 404/403)."""
    try:
        turma = Turma.objects.select_related("escola", "ano_letivo").get(
            pk=int(turma_id), escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Turma.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    policies.exigir_papel(usuario, turma.escola, policies.PAPEIS_GESTAO)
    matriculas = list(
        Matricula.objects.filter(turma=turma)
        .select_related("turma__escola", "ano_letivo")
        .order_by("id")
    )
    por_situacao = {}
    for m in matriculas:
        por_situacao[m.situacao] = por_situacao.get(m.situacao, 0) + 1
    finais = {}
    for sit in ResultadoFinal.objects.filter(turma=turma).values_list("situacao", flat=True):
        finais[sit] = finais.get(sit, 0) + 1
    medias = {}
    faltas = {}
    ativas = [m for m in matriculas if m.situacao == Situacao.ATIVA]
    for grade in turma.grade.select_related("disciplina"):
        nome = grade.disciplina.nome
        for calc in calcular_resultados_da_grade(grade, ativas).values():
            if calc["media_final"] is not None:
                medias.setdefault(nome, []).append(calc["media_final"])
            faltas[nome] = faltas.get(nome, 0) + calc["faltas"]
    fechados = {f.periodo_id: f.estado for f in FechamentoPeriodo.objects.filter(turma=turma)}
    return {
        "turma": turma.nome,
        "ano_letivo_id": turma.ano_letivo_id,
        "indicadores": {
            "matriculas_por_situacao": {
                "valor": por_situacao,
                "definicao": "Quantidade de matrículas da turma por situação.",
                "formula": "contagem de Matricula agrupada por situacao",
                "origem": "matriculas.Matricula",
                "periodo": "estado atual",
            },
            "resultados_finais": {
                "valor": finais,
                "definicao": "Resultados finais gravados no fechamento do ano.",
                "formula": "contagem de ResultadoFinal agrupada por situacao; vazio = ano aberto",
                "origem": "avaliacao.ResultadoFinal",
                "periodo": "ano letivo da turma",
            },
            "media_por_disciplina": {
                "valor": {k: _media(v) for k, v in medias.items()},
                "definicao": "Média das médias finais das matrículas ativas com nota.",
                "formula": "soma das médias finais / quantidade de matrículas ativas com média",
                "origem": "avaliacao.Nota (regra do modelo aplicável)",
                "periodo": "ano letivo, notas lançadas até agora",
            },
            "faltas_por_disciplina": {
                "valor": faltas,
                "definicao": "Total de faltas registradas das matrículas ativas.",
                "formula": "contagem de Frequencia com situacao=falta",
                "origem": "frequencia.Frequencia",
                "periodo": "ano letivo, até agora",
            },
            "periodos_fechados": {
                "valor": sorted(p for p, e in fechados.items() if e == "fechado"),
                "definicao": "Ids dos períodos fechados para a turma.",
                "formula": "FechamentoPeriodo com estado fechado",
                "origem": "avaliacao.FechamentoPeriodo",
                "periodo": "estado atual",
            },
        },
    }
