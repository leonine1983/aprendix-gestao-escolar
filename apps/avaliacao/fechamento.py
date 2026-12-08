"""Fechamento de período e de ano, resultado final persistido e reabertura auditada.

Só a gestão (gestor da escola ou administrador da rede) fecha e reabre. Período fechado
não aceita lançamentos; o ano só fecha com todos os períodos da turma fechados e sem
disciplina incompleta. A reabertura exige justificativa e fica na auditoria (que guarda
o resultado anterior de cada matrícula, só por id).
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import PeriodoLetivo, Turma, TurmaDisciplina
from apps.instituicoes import policies
from apps.matriculas.models import Matricula, Situacao

from . import prazos
from .configuracao import _melhor, modelo_aplicavel, modelo_da_turma
from .models import (
    EstadoFechamento,
    EstadoModelo,
    FechamentoPeriodo,
    Modalidade,
    ModeloAvaliacao,
    Nota,
    ParecerDescritivo,
    ResultadoFinal,
    SituacaoFinal,
)
from .regras import SituacaoAno
from .services import _contexto, resultado_do_ano_da_matricula


def _obter_turma(usuario, turma_id):
    try:
        turma = Turma.objects.select_related("escola", "ano_letivo").get(
            pk=int(turma_id), escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Turma.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    policies.exigir_papel(usuario, turma.escola, policies.PAPEIS_GESTAO)
    return turma


def _periodo(turma, periodo_id):
    try:
        return PeriodoLetivo.objects.get(pk=int(periodo_id), ano_letivo_id=turma.ano_letivo_id)
    except (PeriodoLetivo.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError("Período inválido para esta turma.") from exc


def _justificativa(texto):
    texto = " ".join((texto or "").split())
    if not 10 <= len(texto) <= 500:
        raise ValidationError("Informe a justificativa (10 a 500 caracteres).")
    return texto


def _turma_de_parecer(turma):
    modelo = modelo_da_turma(turma)
    return modelo is not None and modelo.modalidade == Modalidade.PARECER


def pendencias_do_periodo(turma, periodo):
    """Pares (matrícula ativa, disciplina) sem nota no período.

    Em turma de parecer descritivo (Educação Infantil), a pendência é a matrícula ativa sem
    parecer geral no período (disciplina `None`).
    """
    ativas = list(
        Matricula.objects.filter(turma=turma, situacao=Situacao.ATIVA).values_list("pk", flat=True)
    )
    if _turma_de_parecer(turma):
        com_parecer = set(
            ParecerDescritivo.objects.filter(
                periodo=periodo, matricula__turma=turma, turma_disciplina__isnull=True
            ).values_list("matricula_id", flat=True)
        )
        return [(m, None) for m in ativas if m not in com_parecer]
    grades = list(turma.grade.values_list("pk", flat=True))
    com_nota = set(
        Nota.objects.filter(periodo=periodo, turma_disciplina__turma=turma).values_list(
            "matricula_id", "turma_disciplina_id"
        )
    )
    return [(m, g) for m in ativas for g in grades if (m, g) not in com_nota]


def pendencias_em_lote(pares):
    """Mesma regra de `pendencias_do_periodo`, para vários (turma, período) de uma vez.

    Devolve {(turma_id, periodo_id): [(matrícula_id, disciplina_id | None), ...]} com o mesmo
    conteúdo e a mesma ordem da versão individual. O número de consultas não depende de quantas
    turmas ou períodos vêm em `pares` (usada pela API do professor; equivalência testada).
    """
    pares = list(pares)
    if not pares:
        return {}
    turmas = {t.pk: t for t, _p in pares}
    periodos = {p.pk for _t, p in pares}
    ativas = {}
    for turma_id, pk in Matricula.objects.filter(
        turma_id__in=turmas, situacao=Situacao.ATIVA
    ).values_list("turma_id", "pk"):
        ativas.setdefault(turma_id, []).append(pk)
    # modelos publicados (sem disciplina) das redes/anos envolvidos, escolhidos em memória
    modelos = list(
        ModeloAvaliacao.objects.filter(
            ano_letivo_id__in={t.ano_letivo_id for t in turmas.values()},
            rede_id__in={t.escola.rede_id for t in turmas.values()},
            estado=EstadoModelo.PUBLICADO,
            disciplina__isnull=True,
        )
    )

    def de_parecer(turma):
        candidatos = [
            m
            for m in modelos
            if m.ano_letivo_id == turma.ano_letivo_id
            and m.rede_id == turma.escola.rede_id
            and (m.escola_id is None or m.escola_id == turma.escola_id)
            and (m.etapa_id is None or m.etapa_id == turma.etapa_id)
        ]
        modelo = _melhor(candidatos)
        return modelo is not None and modelo.modalidade == Modalidade.PARECER

    parecer = {pk for pk, t in turmas.items() if de_parecer(t)}
    com_parecer = set(
        ParecerDescritivo.objects.filter(
            periodo_id__in=periodos, matricula__turma_id__in=parecer, turma_disciplina__isnull=True
        ).values_list("periodo_id", "matricula_id")
    )
    grades = {}
    for turma_id, pk in TurmaDisciplina.objects.filter(
        turma_id__in=set(turmas) - parecer
    ).values_list("turma_id", "pk"):
        grades.setdefault(turma_id, []).append(pk)
    com_nota = set(
        Nota.objects.filter(
            periodo_id__in=periodos, turma_disciplina__turma_id__in=set(turmas) - parecer
        ).values_list("periodo_id", "matricula_id", "turma_disciplina_id")
    )
    resultado = {}
    for turma, periodo in pares:
        ms = ativas.get(turma.pk, [])
        if turma.pk in parecer:
            resultado[(turma.pk, periodo.pk)] = [
                (m, None) for m in ms if (periodo.pk, m) not in com_parecer
            ]
        else:
            resultado[(turma.pk, periodo.pk)] = [
                (m, g)
                for m in ms
                for g in grades.get(turma.pk, [])
                if (periodo.pk, m, g) not in com_nota
            ]
    return resultado


@transaction.atomic
def fechar_periodo(usuario, turma_id, periodo_id, *, permitir_pendencias=False, request=None):
    turma = _obter_turma(usuario, turma_id)
    periodo = _periodo(turma, periodo_id)
    prazos.travar_turma(turma.pk)
    if ResultadoFinal.objects.filter(turma=turma).exists():
        raise ValidationError("O ano da turma já está fechado.")
    atual = FechamentoPeriodo.objects.filter(turma=turma, periodo=periodo).first()
    if atual is not None and atual.estado == EstadoFechamento.FECHADO:
        raise ValidationError("O período já está fechado.")
    pendencias = pendencias_do_periodo(turma, periodo)
    if pendencias and not permitir_pendencias:
        raise ValidationError(
            f"Há {len(pendencias)} nota(s) sem lançamento neste período; "
            "confirme explicitamente para fechar assim."
        )
    FechamentoPeriodo.objects.update_or_create(
        turma=turma,
        periodo=periodo,
        defaults={"estado": EstadoFechamento.FECHADO, "atualizado_por": usuario},
    )
    registrar(
        "periodo.fechado",
        "Turma",
        turma.pk,
        usuario=usuario,
        escola_id=turma.escola_id,
        antes={"estado": atual.estado if atual else "aberto"},
        depois={"estado": "fechado"},
        contexto=_contexto(
            usuario, turma.escola, {"periodo_id": periodo.pk, "pendencias": len(pendencias)}
        ),
        request=request,
    )


@transaction.atomic
def reabrir_periodo(usuario, turma_id, periodo_id, justificativa, *, request=None):
    turma = _obter_turma(usuario, turma_id)
    periodo = _periodo(turma, periodo_id)
    justificativa = _justificativa(justificativa)
    prazos.travar_turma(turma.pk)
    if ResultadoFinal.objects.filter(turma=turma).exists():
        raise ValidationError("O ano da turma está fechado; reabra o ano primeiro.")
    fechamento = FechamentoPeriodo.objects.filter(
        turma=turma, periodo=periodo, estado=EstadoFechamento.FECHADO
    ).first()
    if fechamento is None:
        raise ValidationError("O período não está fechado.")
    fechamento.estado = EstadoFechamento.ABERTO
    fechamento.atualizado_por = usuario
    fechamento.save()
    registrar(
        "periodo.reaberto",
        "Turma",
        turma.pk,
        usuario=usuario,
        escola_id=turma.escola_id,
        antes={"estado": "fechado"},
        depois={"estado": "aberto"},
        contexto=_contexto(
            usuario, turma.escola, {"periodo_id": periodo.pk, "justificativa": justificativa}
        ),
        request=request,
    )


def _jsonavel(disciplinas, grades):
    saida = {}
    for grade in grades:
        d = disciplinas[grade.disciplina.nome]
        modelo = modelo_aplicavel(grade)
        saida[grade.disciplina.nome] = {
            "turma_disciplina_id": grade.pk,
            "modelo_id": modelo.pk if modelo else None,
            "modelo_versao": modelo.versao if modelo else None,
            "media_final": None if d["media_final"] is None else str(d["media_final"]),
            "resultado": str(d["resultado"]),
            "faltas": d["faltas"],
            "explicacao": d["explicacao"],
        }
    return saida


@transaction.atomic
def fechar_ano(usuario, turma_id, *, evadidos=(), request=None):
    """Grava o resultado final de todas as matrículas da turma (tudo ou nada).

    `evadidos`: ids de matrículas CANCELADAS da turma que a gestão declara evadidas;
    matrícula cancelada fora dessa lista não recebe resultado.
    """
    turma = _obter_turma(usuario, turma_id)
    prazos.travar_turma(turma.pk)
    if ResultadoFinal.objects.filter(turma=turma).exists():
        raise ValidationError("O ano da turma já está fechado.")
    periodos = list(PeriodoLetivo.objects.filter(ano_letivo_id=turma.ano_letivo_id))
    fechados = set(
        FechamentoPeriodo.objects.filter(turma=turma, estado=EstadoFechamento.FECHADO).values_list(
            "periodo_id", flat=True
        )
    )
    if not periodos or any(p.pk not in fechados for p in periodos):
        raise ValidationError("Feche todos os períodos da turma antes de fechar o ano.")
    matriculas = list(
        Matricula.objects.select_for_update()
        .filter(turma=turma)
        .select_related("turma__escola")
        .order_by("pk")
    )
    try:
        evadidos = {int(x) for x in evadidos}
    except (ValueError, TypeError) as exc:
        raise ValidationError("Lista de evadidos inválida.") from exc
    canceladas = {m.pk for m in matriculas if m.situacao == Situacao.CANCELADA}
    if evadidos - canceladas:
        raise ValidationError("Só matrículas canceladas desta turma podem ser declaradas evadidas.")
    grades = list(turma.grade.select_related("disciplina"))
    parecer = _turma_de_parecer(turma)
    gravar, incompletas = [], []
    for m in matriculas:
        if m.situacao == Situacao.CANCELADA:
            if m.pk in evadidos:
                gravar.append((m, SituacaoFinal.EVADIDO, {}, [{"passo": "evadido_declarado"}]))
            continue
        if parecer:  # Educação Infantil: sem nota e sem retenção
            if m.situacao == Situacao.TRANSFERIDA:
                gravar.append((m, SituacaoFinal.TRANSFERIDO, {}, []))
            else:
                gravar.append(
                    (m, SituacaoFinal.APROVADO, {}, [{"passo": "educacao_infantil_sem_retencao"}])
                )
            continue
        r = resultado_do_ano_da_matricula(m)
        if r["situacao"] == SituacaoAno.INCOMPLETO:
            incompletas.append(m.pk)
        elif r["situacao"] == "transferido":
            gravar.append((m, SituacaoFinal.TRANSFERIDO, {}, []))
        else:
            gravar.append(
                (
                    m,
                    SituacaoFinal(r["situacao"]),
                    _jsonavel(r["disciplinas"], grades),
                    r["explicacao"],
                )
            )
    if incompletas:
        raise ValidationError(
            f"{len(incompletas)} matrícula(s) com disciplina sem nota; "
            f"ids: {sorted(incompletas)[:20]}."
        )
    for m, situacao, disciplinas, explicacao in gravar:
        ResultadoFinal.objects.create(
            matricula=m,
            turma=turma,
            situacao=situacao,
            disciplinas=disciplinas,
            explicacao=explicacao,
            fechado_por=usuario,
        )
    contagem = {}
    for _, situacao, _, _ in gravar:
        contagem[str(situacao)] = contagem.get(str(situacao), 0) + 1
    registrar(
        "ano.fechado",
        "Turma",
        turma.pk,
        usuario=usuario,
        escola_id=turma.escola_id,
        depois={"resultados": {str(m.pk): str(s) for m, s, _, _ in gravar}, "contagem": contagem},
        contexto=_contexto(usuario, turma.escola),
        request=request,
    )
    return contagem


@transaction.atomic
def reabrir_ano(usuario, turma_id, justificativa, *, request=None):
    """Apaga os resultados finais da turma (registrados na auditoria) para permitir correção."""
    turma = _obter_turma(usuario, turma_id)
    justificativa = _justificativa(justificativa)
    prazos.travar_turma(turma.pk)
    resultados = list(ResultadoFinal.objects.filter(turma=turma))
    if not resultados:
        raise ValidationError("O ano da turma não está fechado.")
    antes = {str(r.matricula_id): str(r.situacao) for r in resultados}
    ResultadoFinal.objects.filter(turma=turma).delete()
    registrar(
        "ano.reaberto",
        "Turma",
        turma.pk,
        usuario=usuario,
        escola_id=turma.escola_id,
        antes={"resultados": antes},
        contexto=_contexto(usuario, turma.escola, {"justificativa": justificativa}),
        request=request,
    )


def resultado_final(usuario, matricula_id):
    """Resultado final gravado (None se o ano está aberto); 404 fora do escopo."""
    try:
        matricula = Matricula.objects.select_related("turma__escola").get(
            pk=int(matricula_id), turma__escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    return ResultadoFinal.objects.filter(matricula=matricula).first()
