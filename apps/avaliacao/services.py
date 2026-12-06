"""Lançamento de notas, recuperação e decisão de conselho, e cálculo do resultado.

Notas e recuperação: professor atribuído à disciplina (com vínculo vigente) ou
administração da escola. Conselho: só gestor ou administrador da rede, com justificativa.
Toda alteração é auditada com antes/depois por id (sem nomes).
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import Http404

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import PeriodoLetivo
from apps.frequencia.models import Frequencia, Presenca
from apps.frequencia.services import exigir_pode_lancar, obter_grade
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula, Situacao

from . import prazos, regras
from .configuracao import configuracao_da_rede
from .models import DecisaoConselho, Nota, NotaRecuperacao


def _valor(texto):
    """Converte para Decimal 0..10 com até 2 casas; qualquer outra coisa é recusada."""
    if isinstance(texto, bool) or texto is None:
        raise ValidationError("Nota inválida.")
    try:
        valor = Decimal(str(texto).strip().replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError("Nota inválida.") from exc
    if not valor.is_finite() or valor < 0 or valor > 10 or valor != valor.quantize(Decimal("0.01")):
        raise ValidationError("A nota deve estar entre 0 e 10, com até duas casas decimais.")
    return valor.quantize(Decimal("0.01"))


def _matricula_da_turma(matricula_id, grade, situacoes=(Situacao.ATIVA,)):
    try:
        matricula = Matricula.objects.select_for_update().get(
            pk=int(matricula_id), turma_id=grade.turma_id
        )
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError("Matrícula não pertence a esta turma.") from exc
    if matricula.situacao not in situacoes:
        raise ValidationError("A situação da matrícula não permite este lançamento.")
    return matricula


def _contexto(usuario, escola, extra=None):
    ctx = dict(extra or {})
    if policies.acesso_privilegiado(usuario, escola):
        ctx["acesso_privilegiado"] = True
    return ctx


def _exigir_pode_lancar_nota(usuario, grade):
    """Como na frequência, mais o coordenador quando a rede habilitou essa chave."""
    try:
        exigir_pode_lancar(usuario, grade)
    except PermissionDenied:
        escola = grade.turma.escola
        if (
            Papel.COORDENADOR in policies.papeis_na_escola(usuario, escola)
            and configuracao_da_rede(escola.rede_id).coordenador_pode_lancar
        ):
            return
        raise


@transaction.atomic
def lancar_nota(usuario, turma_disciplina_id, matricula_id, periodo_id, valor, *, request=None):
    grade = obter_grade(usuario, turma_disciplina_id)
    _exigir_pode_lancar_nota(usuario, grade)
    from .lancamento import exigir_lancamento_direto  # evita import circular

    exigir_lancamento_direto(grade)
    valor = _valor(valor)
    try:
        periodo = PeriodoLetivo.objects.get(
            pk=int(periodo_id), ano_letivo_id=grade.turma.ano_letivo_id
        )
    except (PeriodoLetivo.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError("Período inválido para esta turma.") from exc
    prazos.exigir_lancamento_aberto(usuario, grade, periodo)
    matricula = _matricula_da_turma(matricula_id, grade)
    try:
        with transaction.atomic():
            nota, criada = Nota.objects.select_for_update().get_or_create(
                matricula=matricula,
                turma_disciplina=grade,
                periodo=periodo,
                defaults={"valor": valor},
            )
    except IntegrityError as exc:
        raise ValidationError("Conflito ao gravar; tente novamente.") from exc
    antes = None if criada else {"valor": str(nota.valor)}
    if criada or nota.valor != valor:
        if not criada:
            nota.valor = valor
            nota.save(update_fields=["valor", "atualizado_em"])
        registrar(
            "nota.lancada",
            "Nota",
            nota.pk,
            usuario=usuario,
            escola_id=grade.turma.escola_id,
            antes=antes,
            depois={"valor": str(valor)},
            contexto=_contexto(
                usuario,
                grade.turma.escola,
                {
                    "matricula_id": matricula.pk,
                    "turma_disciplina_id": grade.pk,
                    "periodo_id": periodo.pk,
                },
            ),
            request=request,
        )
    return nota


@transaction.atomic
def lancar_recuperacao(usuario, turma_disciplina_id, matricula_id, valor, *, request=None):
    grade = obter_grade(usuario, turma_disciplina_id)
    _exigir_pode_lancar_nota(usuario, grade)
    valor = _valor(valor)
    prazos.travar_turma(grade.turma_id)
    matricula = _matricula_da_turma(matricula_id, grade, (Situacao.ATIVA, Situacao.CONCLUIDA))
    prazos.exigir_ano_aberto(matricula)
    try:
        with transaction.atomic():
            rec, criada = NotaRecuperacao.objects.select_for_update().get_or_create(
                matricula=matricula, turma_disciplina=grade, defaults={"valor": valor}
            )
    except IntegrityError as exc:
        raise ValidationError("Conflito ao gravar; tente novamente.") from exc
    antes = None if criada else {"valor": str(rec.valor)}
    if criada or rec.valor != valor:
        if not criada:
            rec.valor = valor
            rec.save(update_fields=["valor", "atualizado_em"])
        registrar(
            "recuperacao.lancada",
            "NotaRecuperacao",
            rec.pk,
            usuario=usuario,
            escola_id=grade.turma.escola_id,
            antes=antes,
            depois={"valor": str(valor)},
            contexto=_contexto(
                usuario,
                grade.turma.escola,
                {"matricula_id": matricula.pk, "turma_disciplina_id": grade.pk},
            ),
            request=request,
        )
    return rec


@transaction.atomic
def decidir_conselho(usuario, turma_disciplina_id, matricula_id, justificativa, *, request=None):
    """Aprova pelo conselho (só gestor/admin, com justificativa). Não altera a média."""
    grade = obter_grade(usuario, turma_disciplina_id)
    policies.exigir_papel(usuario, grade.turma.escola, policies.PAPEIS_GESTAO)
    justificativa = " ".join((justificativa or "").split())
    if not 10 <= len(justificativa) <= 500:
        raise ValidationError("Informe a justificativa (10 a 500 caracteres).")
    from .configuracao import parametros_da_grade  # evita import circular

    if not parametros_da_grade(grade).conselho_permitido:
        raise ValidationError("A regra desta disciplina não admite decisão de conselho.")
    prazos.travar_turma(grade.turma_id)
    matricula = _matricula_da_turma(matricula_id, grade, (Situacao.ATIVA, Situacao.CONCLUIDA))
    prazos.exigir_ano_aberto(matricula)
    resultado = calcular_resultado(matricula, grade)
    if resultado["resultado"] in (
        regras.Resultado.APROVADO,
        regras.Resultado.APROVADO_RECUPERACAO,
        regras.Resultado.SEM_NOTAS,
    ):
        raise ValidationError("O conselho só decide sobre disciplinas sem aprovação por nota.")
    try:
        with transaction.atomic():
            DecisaoConselho.objects.create(
                matricula=matricula,
                turma_disciplina=grade,
                justificativa=justificativa,
                decidido_por=usuario,
            )
    except IntegrityError as exc:
        raise ValidationError("O conselho já decidiu sobre esta disciplina.") from exc
    registrar(
        "conselho.aprovacao",
        "Matricula",
        matricula.pk,
        usuario=usuario,
        escola_id=grade.turma.escola_id,
        depois={"turma_disciplina_id": grade.pk},
        contexto=_contexto(usuario, grade.turma.escola, {"justificativa": justificativa}),
        request=request,
    )


def _montar_resultado(parametros, grade, notas, rec, conselho, faltas):
    calculo = regras.avaliar_disciplina(
        [(ordem, valor) for ordem, valor in notas],
        rec,
        conselho,
        faltas,
        grade.carga_horaria_anual,
        parametros,
    )
    return {
        "media_final": calculo.media_final,
        "resultado": calculo.resultado,
        "faltas": faltas,
        "permite_dependencia": parametros.permite_dependencia,
        "explicacao": calculo.passos,
    }


def calcular_resultado(matricula, grade):
    """Média final e resultado de uma matrícula numa disciplina (leitura, sem efeitos).

    Usa a regra do modelo aplicável (ou o padrão confirmado) e devolve a explicação do cálculo.
    """
    from .configuracao import parametros_da_grade  # evita import circular

    parametros = parametros_da_grade(grade)
    notas = list(
        Nota.objects.filter(matricula=matricula, turma_disciplina=grade)
        .order_by("periodo__ordem")
        .values_list("periodo__ordem", "valor")
    )
    rec = (
        NotaRecuperacao.objects.filter(matricula=matricula, turma_disciplina=grade)
        .values_list("valor", flat=True)
        .first()
    )
    conselho = DecisaoConselho.objects.filter(matricula=matricula, turma_disciplina=grade).exists()
    faltas = Frequencia.objects.filter(
        matricula=matricula, aula__turma_disciplina=grade, situacao=Presenca.FALTA
    ).count()
    return _montar_resultado(parametros, grade, notas, rec, conselho, faltas)


def calcular_resultados_da_grade(grade, matriculas):
    """Mesmo cálculo de `calcular_resultado` para várias matrículas, em 4 consultas fixas.

    Devolve {matricula_id: resultado}. O resultado é idêntico ao individual (testado).
    """
    from .configuracao import parametros_da_grade  # evita import circular

    ids = [m.pk for m in matriculas]
    parametros = parametros_da_grade(grade)
    notas = {}
    for mid, ordem, valor in (
        Nota.objects.filter(matricula_id__in=ids, turma_disciplina=grade)
        .order_by("periodo__ordem")
        .values_list("matricula_id", "periodo__ordem", "valor")
    ):
        notas.setdefault(mid, []).append((ordem, valor))
    recs = dict(
        NotaRecuperacao.objects.filter(matricula_id__in=ids, turma_disciplina=grade).values_list(
            "matricula_id", "valor"
        )
    )
    conselhos = set(
        DecisaoConselho.objects.filter(matricula_id__in=ids, turma_disciplina=grade).values_list(
            "matricula_id", flat=True
        )
    )
    faltas = dict(
        Frequencia.objects.filter(
            matricula_id__in=ids, aula__turma_disciplina=grade, situacao=Presenca.FALTA
        )
        .values("matricula_id")
        .annotate(n=Count("pk"))
        .values_list("matricula_id", "n")
    )
    return {
        mid: _montar_resultado(
            parametros,
            grade,
            notas.get(mid, []),
            recs.get(mid),
            mid in conselhos,
            faltas.get(mid, 0),
        )
        for mid in ids
    }


def resultado_do_ano_da_matricula(matricula):
    """Resultado do ano da matrícula (leitura, sem efeitos): aprovado, reprovado, etc.

    Matrícula transferida devolve 'transferido'; outras situações não encerradas pedem
    decisão própria (evasão/cancelamento ainda não definidos) e devolvem None.
    """
    from .configuracao import configuracao_da_rede  # evita import circular

    if matricula.situacao == Situacao.TRANSFERIDA:
        return {"situacao": "transferido", "disciplinas": {}, "explicacao": []}
    if matricula.situacao not in (Situacao.ATIVA, Situacao.CONCLUIDA):
        return {"situacao": None, "disciplinas": {}, "explicacao": []}
    config = configuracao_da_rede(matricula.turma.escola.rede_id)
    por_disciplina = {
        grade.disciplina.nome: calcular_resultado(matricula, grade)
        for grade in matricula.turma.grade.select_related("disciplina")
    }
    situacao, passos = regras.resultado_do_ano(
        [(d["resultado"], d["permite_dependencia"]) for d in por_disciplina.values()],
        config.dependencia_habilitada,
        config.dependencia_max_disciplinas or 0,
    )
    return {"situacao": situacao, "disciplinas": por_disciplina, "explicacao": passos}


def resultado_da_matricula(usuario, matricula_id):
    """Resultado por disciplina, só para quem pode ver a escola da turma (senão 404)."""
    try:
        matricula = Matricula.objects.select_related("turma__escola").get(
            pk=matricula_id, turma__escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    return {
        grade.disciplina.nome: calcular_resultado(matricula, grade)
        for grade in matricula.turma.grade.select_related("disciplina")
    }
