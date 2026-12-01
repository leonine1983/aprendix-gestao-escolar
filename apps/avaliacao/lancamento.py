"""Lançamento por critério: avaliações, notas de avaliação e nota do período calculada.

A nota do período (`Nota`) passa a ser CALCULADA no servidor quando a disciplina tem modelo
de nota numérica aplicável: soma dos pontos das avaliações, proporcional à pontuação total
do modelo, na escala de 0 a 10 (arredondamento comercial, duas casas). Sem modelo aplicável,
vale o lançamento direto de antes.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.http import Http404

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import PeriodoLetivo, TurmaDisciplina
from apps.frequencia.services import obter_grade
from apps.matriculas.models import Matricula, Situacao

from . import prazos
from .configuracao import modelo_aplicavel
from .models import (
    Avaliacao,
    CriterioAvaliacao,
    Modalidade,
    Nota,
    NotaAvaliacao,
)
from .services import _contexto, _exigir_pode_lancar_nota

DOIS = Decimal("0.01")


def _pontos(valor, maximo=None):
    if isinstance(valor, bool) or valor is None:
        raise ValidationError("Valor inválido.")
    try:
        d = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError("Valor inválido.") from exc
    if not d.is_finite() or d < 0 or d > Decimal("1000") or d != d.quantize(DOIS):
        raise ValidationError("Use um valor de 0 a 1000 com até duas casas decimais.")
    d = d.quantize(DOIS)
    if maximo is not None and d > maximo:
        raise ValidationError("A nota excede a pontuação da avaliação.")
    return d


def usa_criterios(grade):
    """Modelo de nota numérica aplicável à disciplina, ou None (vale o lançamento direto)."""
    modelo = modelo_aplicavel(grade)
    if modelo is not None and modelo.modalidade == Modalidade.NOTA_NUMERICA:
        return modelo
    return None


def nota_do_periodo(matricula, grade, periodo, modelo):
    """Nota 0..10 calculada ou None se o aluno não tem nenhuma nota de avaliação no período."""
    agregado = NotaAvaliacao.objects.filter(
        matricula=matricula, avaliacao__turma_disciplina=grade, avaliacao__periodo=periodo
    ).aggregate(total=Sum("valor"))["total"]
    if agregado is None:
        return None
    nota = agregado / modelo.pontuacao_total * 10
    return min(nota, Decimal(10)).quantize(DOIS, rounding=ROUND_HALF_UP)


def _recalcular(usuario, matricula, grade, periodo, modelo, request):
    novo = nota_do_periodo(matricula, grade, periodo, modelo)
    atual = Nota.objects.filter(
        matricula=matricula, turma_disciplina=grade, periodo=periodo
    ).first()
    antes = None if atual is None else {"valor": str(atual.valor)}
    if novo is None:
        if atual is None:
            return
        pk = atual.pk
        atual.delete()
        acao, depois = "nota.removida", None
    else:
        if atual is not None and atual.valor == novo:
            return
        if atual is None:
            atual = Nota.objects.create(
                matricula=matricula, turma_disciplina=grade, periodo=periodo, valor=novo
            )
        else:
            atual.valor = novo
            atual.save(update_fields=["valor", "atualizado_em"])
        pk, acao, depois = atual.pk, "nota.calculada", {"valor": str(novo)}
    registrar(
        acao,
        "Nota",
        pk,
        usuario=usuario,
        escola_id=grade.turma.escola_id,
        antes=antes,
        depois=depois,
        contexto=_contexto(
            usuario,
            grade.turma.escola,
            {
                "matricula_id": matricula.pk,
                "turma_disciplina_id": grade.pk,
                "periodo_id": periodo.pk,
                "modelo_id": modelo.pk,
            },
        ),
        request=request,
    )


@transaction.atomic
def criar_avaliacao(
    usuario,
    turma_disciplina_id,
    periodo_id,
    criterio_id,
    descricao,
    pontuacao_maxima,
    *,
    request=None,
):
    grade = obter_grade(usuario, turma_disciplina_id)
    _exigir_pode_lancar_nota(usuario, grade)
    TurmaDisciplina.objects.select_for_update().get(pk=grade.pk)  # serializa a soma por critério
    modelo = usa_criterios(grade)
    if modelo is None:
        raise ValidationError("Esta disciplina não tem modelo de avaliação por critérios.")
    try:
        periodo = PeriodoLetivo.objects.get(
            pk=int(periodo_id), ano_letivo_id=grade.turma.ano_letivo_id
        )
        criterio = CriterioAvaliacao.objects.get(pk=int(criterio_id), modelo=modelo)
    except (
        PeriodoLetivo.DoesNotExist,
        CriterioAvaliacao.DoesNotExist,
        ValueError,
        TypeError,
    ) as exc:
        raise ValidationError("Período ou critério inválido para esta disciplina.") from exc
    prazos.exigir_lancamento_aberto(usuario, grade, periodo)
    descricao = " ".join(str(descricao or "").split())
    if not descricao or len(descricao) > 120:
        raise ValidationError("Descrição inválida (até 120 caracteres).")
    pontos = _pontos(pontuacao_maxima)
    if pontos <= 0:
        raise ValidationError("A pontuação da avaliação deve ser positiva.")
    existentes = Avaliacao.objects.filter(turma_disciplina=grade, periodo=periodo)
    if existentes.exclude(criterio__modelo=modelo).exists():
        raise ValidationError("Este período já usa outra versão do modelo de avaliação.")
    usado = existentes.filter(criterio=criterio).aggregate(t=Sum("pontuacao_maxima"))["t"] or 0
    if usado + pontos > criterio.pontuacao_maxima:
        raise ValidationError(
            f"O critério '{criterio.nome}' tem {criterio.pontuacao_maxima} pontos; "
            f"já distribuídos {usado}."
        )
    if existentes.filter(criterio=criterio, descricao__iexact=descricao).exists():
        raise ValidationError("Já existe avaliação com esta descrição neste critério.")
    avaliacao = Avaliacao.objects.create(
        turma_disciplina=grade,
        periodo=periodo,
        criterio=criterio,
        descricao=descricao,
        pontuacao_maxima=pontos,
        criado_por=usuario,
    )
    registrar(
        "avaliacao.criada",
        "Avaliacao",
        avaliacao.pk,
        usuario=usuario,
        escola_id=grade.turma.escola_id,
        depois={
            "descricao": descricao,
            "pontuacao_maxima": str(pontos),
            "criterio_id": criterio.pk,
            "periodo_id": periodo.pk,
        },
        contexto=_contexto(usuario, grade.turma.escola, {"turma_disciplina_id": grade.pk}),
        request=request,
    )
    return avaliacao


def _obter_avaliacao(usuario, avaliacao_id):
    try:
        av = Avaliacao.objects.select_related(
            "turma_disciplina__turma__escola", "periodo", "criterio__modelo"
        ).get(pk=int(avaliacao_id))
    except (Avaliacao.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    grade = obter_grade(usuario, av.turma_disciplina_id)  # 404 fora do escopo
    _exigir_pode_lancar_nota(usuario, grade)
    return av, grade


@transaction.atomic
def lancar_notas_avaliacao(usuario, avaliacao_id, notas, *, request=None):
    """Grava {matricula_id: valor} de uma avaliação; valor None apaga. Tudo ou nada."""
    av, grade = _obter_avaliacao(usuario, avaliacao_id)
    prazos.exigir_lancamento_aberto(usuario, grade, av.periodo)
    TurmaDisciplina.objects.select_for_update().get(pk=grade.pk)
    if not isinstance(notas, dict) or not notas:
        raise ValidationError("Informe as notas.")
    modelo = av.criterio.modelo
    try:
        ids = sorted(int(k) for k in notas)
    except (ValueError, TypeError) as exc:
        raise ValidationError("Matrícula inválida.") from exc
    por_id = {int(k): v for k, v in notas.items()}
    matriculas = {
        m.pk: m
        for m in Matricula.objects.select_for_update()
        .filter(pk__in=ids, turma_id=grade.turma_id)
        .order_by("pk")
    }
    if set(matriculas) != set(ids):
        raise ValidationError("Matrícula não pertence a esta turma.")
    if any(m.situacao != Situacao.ATIVA for m in matriculas.values()):
        raise ValidationError("A situação da matrícula não permite este lançamento.")
    validados = {
        mid: (None if por_id[mid] is None else _pontos(por_id[mid], av.pontuacao_maxima))
        for mid in ids
    }
    for mid in ids:
        matricula, valor = matriculas[mid], validados[mid]
        atual = NotaAvaliacao.objects.filter(avaliacao=av, matricula=matricula).first()
        antes = None if atual is None else {"valor": str(atual.valor)}
        if valor is None:
            if atual is None:
                continue
            atual.delete()
        elif atual is None:
            NotaAvaliacao.objects.create(avaliacao=av, matricula=matricula, valor=valor)
        elif atual.valor != valor:
            atual.valor = valor
            atual.save(update_fields=["valor", "atualizado_em"])
        else:
            continue
        registrar(
            "nota_avaliacao.lancada",
            "NotaAvaliacao",
            av.pk,
            usuario=usuario,
            escola_id=grade.turma.escola_id,
            antes=antes,
            depois=None if valor is None else {"valor": str(valor)},
            contexto=_contexto(
                usuario,
                grade.turma.escola,
                {"avaliacao_id": av.pk, "matricula_id": matricula.pk},
            ),
            request=request,
        )
        _recalcular(usuario, matricula, grade, av.periodo, modelo, request)
    return av


@transaction.atomic
def excluir_avaliacao(usuario, avaliacao_id, *, request=None):
    """Só avaliações sem nenhuma nota lançada."""
    av, grade = _obter_avaliacao(usuario, avaliacao_id)
    prazos.exigir_lancamento_aberto(usuario, grade, av.periodo)
    TurmaDisciplina.objects.select_for_update().get(pk=grade.pk)
    if av.notas.exists():
        raise ValidationError("A avaliação já tem notas e não pode ser excluída.")
    registrar(
        "avaliacao.excluida",
        "Avaliacao",
        av.pk,
        usuario=usuario,
        escola_id=grade.turma.escola_id,
        antes={"descricao": av.descricao, "pontuacao_maxima": str(av.pontuacao_maxima)},
        contexto=_contexto(usuario, grade.turma.escola, {"turma_disciplina_id": grade.pk}),
        request=request,
    )
    av.delete()


@transaction.atomic
def editar_avaliacao(usuario, avaliacao_id, *, descricao=None, pontuacao_maxima=None, request=None):
    """Muda a descrição; a pontuação só muda sem notas (senão alteraria notas já feitas)."""
    av, grade = _obter_avaliacao(usuario, avaliacao_id)
    prazos.exigir_lancamento_aberto(usuario, grade, av.periodo)
    TurmaDisciplina.objects.select_for_update().get(pk=grade.pk)
    av = Avaliacao.objects.select_related("criterio").get(pk=av.pk)
    nova_descricao, novos_pontos = av.descricao, av.pontuacao_maxima
    if descricao is not None:
        nova_descricao = " ".join(str(descricao).split())
        if not nova_descricao or len(nova_descricao) > 120:
            raise ValidationError("Descrição inválida (até 120 caracteres).")
    outras = Avaliacao.objects.filter(
        turma_disciplina=grade, periodo=av.periodo, criterio=av.criterio
    ).exclude(pk=av.pk)
    if outras.filter(descricao__iexact=nova_descricao).exists():
        raise ValidationError("Já existe avaliação com esta descrição neste critério.")
    if pontuacao_maxima is not None:
        novos_pontos = _pontos(pontuacao_maxima)
        if novos_pontos <= 0:
            raise ValidationError("A pontuação da avaliação deve ser positiva.")
        if novos_pontos != av.pontuacao_maxima:
            if av.notas.exists():
                raise ValidationError("A avaliação já tem notas: só a descrição pode ser alterada.")
            usado = outras.aggregate(t=Sum("pontuacao_maxima"))["t"] or 0
            if usado + novos_pontos > av.criterio.pontuacao_maxima:
                raise ValidationError(
                    f"O critério '{av.criterio.nome}' tem {av.criterio.pontuacao_maxima} pontos; "
                    f"já distribuídos {usado} nas outras avaliações."
                )
    if (nova_descricao, novos_pontos) == (av.descricao, av.pontuacao_maxima):
        return av  # nada mudou: sem escrita e sem auditoria
    antes = {"descricao": av.descricao, "pontuacao_maxima": str(av.pontuacao_maxima)}
    av.descricao, av.pontuacao_maxima = nova_descricao, novos_pontos
    av.save(update_fields=["descricao", "pontuacao_maxima"])
    registrar(
        "avaliacao.editada",
        "Avaliacao",
        av.pk,
        usuario=usuario,
        escola_id=grade.turma.escola_id,
        antes=antes,
        depois={"descricao": nova_descricao, "pontuacao_maxima": str(novos_pontos)},
        contexto=_contexto(usuario, grade.turma.escola, {"turma_disciplina_id": grade.pk}),
        request=request,
    )
    return av


def exigir_lancamento_direto(grade):
    """Recusa o lançamento direto quando a disciplina usa critérios."""
    if usa_criterios(grade) is not None:
        raise ValidationError("Esta disciplina usa avaliações por critério; lance por avaliação.")
