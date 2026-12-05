"""Cálculo dos indicadores de gestão por escola e por turma.

Só gestão (administrador da rede, gestor) e coordenação veem indicadores; escola fora do
escopo é 404. Os valores saem de consultas agregadas (sem carregar estudantes) e não trazem
nenhum dado pessoal. Cada consulta é auditada com ids.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count
from django.http import Http404
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.avaliacao.models import ResultadoFinal, SituacaoFinal
from apps.estrutura_academica.models import AnoLetivo, Turma
from apps.frequencia.models import Frequencia, Presenca
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula, Situacao

from .catalogo import CATALOGO, NAO_CALCULADOS

PAPEIS_QUE_VEEM = policies.PAPEIS_GESTAO | {Papel.COORDENADOR}
APROVADOS = (
    SituacaoFinal.APROVADO,
    SituacaoFinal.APROVADO_CONSELHO,
    SituacaoFinal.APROVADO_DEPENDENCIA,
)


def _pct(parte, base):
    if not base:
        return None
    return (Decimal(parte) * 100 / Decimal(base)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _medida(valor, base):
    return {"valor": valor, "base": base, "sem_dados": valor is None}


def _contagens(consulta, chave_turma, campo):
    """{turma_id: {valor_do_campo: n}} numa única consulta agregada."""
    saida = {}
    for linha in consulta.values(chave_turma, campo).annotate(n=Count("pk")):
        saida.setdefault(linha[chave_turma], {})[linha[campo]] = linha["n"]
    return saida


def _soma(por_turma, ids):
    total = {}
    for i in ids:
        for chave, n in por_turma.get(i, {}).items():
            total[chave] = total.get(chave, 0) + n
    return total


def _valores(codigo, mat, vagas, freq, res):
    if codigo == "matriculas_ativas":
        n = mat.get(Situacao.ATIVA, 0)
        return _medida(n, n)
    if codigo == "taxa_ocupacao":
        return _medida(_pct(mat.get(Situacao.ATIVA, 0), vagas), vagas)
    if codigo == "taxa_presenca":
        base = sum(freq.values())
        return _medida(_pct(freq.get(Presenca.PRESENTE, 0), base), base)
    base = sum(n for s, n in res.items() if s != SituacaoFinal.TRANSFERIDO)
    if codigo == "taxa_aprovacao":
        return _medida(_pct(sum(res.get(s, 0) for s in APROVADOS), base), base)
    if codigo == "taxa_reprovacao":
        return _medida(_pct(res.get(SituacaoFinal.REPROVADO, 0), base), base)
    return _medida(_pct(res.get(SituacaoFinal.EVADIDO, 0), base), base)  # taxa_abandono


def _ano(escola, ano_letivo_id):
    anos = AnoLetivo.objects.filter(rede_id=escola.rede_id)
    if ano_letivo_id is None:
        ano = anos.order_by("-ano").first()
    else:
        try:
            ano = anos.get(pk=int(ano_letivo_id))
        except (AnoLetivo.DoesNotExist, ValueError, TypeError) as exc:
            raise Http404 from exc
    return ano


def indicadores_da_escola(usuario, escola_id, ano_letivo_id=None, *, hoje=None, request=None):
    escola = policies.obter_escola(usuario, escola_id)
    policies.exigir_papel(usuario, escola, PAPEIS_QUE_VEEM)
    ano = _ano(escola, ano_letivo_id)
    if ano is None:
        return {"escola": escola, "ano": None, "indicadores": [], "nao_calculados": NAO_CALCULADOS}
    hoje = hoje or timezone.localdate()
    turmas = list(Turma.objects.filter(escola=escola, ano_letivo=ano).order_by("nome", "pk"))
    ids = [t.pk for t in turmas]
    mat = _contagens(Matricula.objects.filter(turma_id__in=ids), "turma_id", "situacao")
    freq = _contagens(
        Frequencia.objects.filter(aula__turma_disciplina__turma_id__in=ids, aula__data__lte=hoje),
        "aula__turma_disciplina__turma_id",
        "situacao",
    )
    res = _contagens(ResultadoFinal.objects.filter(turma_id__in=ids), "turma_id", "situacao")
    vagas = {t.pk: t.vagas for t in turmas}
    indicadores = []
    for ind in CATALOGO:
        total = _valores(
            ind.codigo, _soma(mat, ids), sum(vagas.values()), _soma(freq, ids), _soma(res, ids)
        )
        por_turma = [
            {
                "turma_id": t.pk,
                "turma": t.nome,
                **_valores(
                    ind.codigo,
                    mat.get(t.pk, {}),
                    t.vagas,
                    freq.get(t.pk, {}),
                    res.get(t.pk, {}),
                ),
            }
            for t in turmas
        ]
        indicadores.append({"definicao": ind, "escola": total, "turmas": por_turma})
    registrar(
        "indicadores.consultados",
        "Escola",
        escola.pk,
        usuario=usuario,
        escola_id=escola.pk,
        contexto={"ano_letivo_id": ano.pk},
        request=request,
    )
    return {
        "escola": escola,
        "ano": ano,
        "indicadores": indicadores,
        "nao_calculados": NAO_CALCULADOS,
    }
