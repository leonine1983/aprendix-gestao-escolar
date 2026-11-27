"""Pareceres, registros de desenvolvimento (Educação Infantil) e conceitos/habilidades.

Mesmas travas das notas: período fechado, prazo e ano fechado. O texto livre (que pode trazer
dados de crianças) NUNCA vai para a auditoria: só tamanhos e ids.
"""

import unicodedata

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import PeriodoLetivo
from apps.frequencia.services import obter_grade
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula, Situacao

from . import prazos
from .configuracao import configuracao_da_rede, modelo_aplicavel, modelo_da_turma
from .models import (
    CampoExperiencia,
    ConceitoLancado,
    Modalidade,
    NivelEscala,
    ParecerDescritivo,
    RegistroDesenvolvimento,
)
from .services import _contexto, _exigir_pode_lancar_nota

MAX_PARECER = 4000
MAX_DESENVOLVIMENTO = 2000


def _texto(valor, maximo):
    if not isinstance(valor, str):
        raise ValidationError("Texto inválido.")
    limpo = "".join(
        c
        for c in unicodedata.normalize("NFC", valor)
        if c in "\n\t" or unicodedata.category(c)[0] != "C"
    ).strip()
    if not limpo or len(limpo) > maximo:
        raise ValidationError(f"Informe o texto (até {maximo} caracteres).")
    return limpo


def _matricula(usuario, matricula_id):
    try:
        return Matricula.objects.select_related("turma__escola", "turma__ano_letivo").get(
            pk=int(matricula_id), turma__escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc


def _periodo(turma, periodo_id):
    try:
        return PeriodoLetivo.objects.get(pk=int(periodo_id), ano_letivo_id=turma.ano_letivo_id)
    except (PeriodoLetivo.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError("Período inválido para esta turma.") from exc


def _professor_da_turma(usuario, turma):
    return turma.grade.filter(professor=usuario).exists() and (
        Papel.PROFESSOR in policies.papeis_na_escola(usuario, turma.escola)
    )


def _exigir_pode_registrar(usuario, turma):
    """Administração da escola, professor da turma, ou coordenador se a rede habilitou."""
    papeis = policies.papeis_na_escola(usuario, turma.escola)
    if papeis & policies.PAPEIS_SECRETARIA or _professor_da_turma(usuario, turma):
        return
    if (
        Papel.COORDENADOR in papeis
        and configuracao_da_rede(turma.escola.rede_id).coordenador_pode_lancar
    ):
        return
    raise PermissionDenied


def _preparar(usuario, matricula_id, periodo_id):
    """Localiza, autoriza e trava; devolve (matrícula, período)."""
    matricula = _matricula(usuario, matricula_id)
    turma = matricula.turma
    _exigir_pode_registrar(usuario, turma)
    periodo = _periodo(turma, periodo_id)
    prazos.exigir_lancamento_aberto_turma(usuario, turma, periodo)
    matricula = Matricula.objects.select_for_update().get(pk=matricula.pk)
    prazos.exigir_ano_aberto(matricula)
    if matricula.situacao != Situacao.ATIVA:
        raise ValidationError("A situação da matrícula não permite este lançamento.")
    return matricula, turma, periodo


def _exigir_modelo_parecer(turma):
    modelo = modelo_da_turma(turma)
    if modelo is None or modelo.modalidade != Modalidade.PARECER:
        raise ValidationError("Esta turma não usa parecer descritivo.")
    return modelo


@transaction.atomic
def registrar_parecer(
    usuario, matricula_id, periodo_id, texto, *, turma_disciplina_id=None, request=None
):
    """Grava (ou substitui) o parecer da matrícula no período; geral se sem disciplina."""
    texto = _texto(texto, MAX_PARECER)
    matricula, turma, periodo = _preparar(usuario, matricula_id, periodo_id)
    grade = None
    if turma_disciplina_id is not None:
        grade = obter_grade(usuario, turma_disciplina_id)
        if grade.turma_id != turma.pk:
            raise ValidationError("A disciplina não pertence à turma da matrícula.")
        modelo = modelo_aplicavel(grade)
        if modelo is None or modelo.modalidade != Modalidade.PARECER:
            raise ValidationError("Esta disciplina não usa parecer descritivo.")
    else:
        _exigir_modelo_parecer(turma)
    atual = ParecerDescritivo.objects.filter(
        matricula=matricula, periodo=periodo, turma_disciplina=grade
    ).first()
    if atual is not None and atual.texto == texto:
        return atual
    tamanho_antes = None if atual is None else len(atual.texto)
    if atual is None:
        atual = ParecerDescritivo.objects.create(
            matricula=matricula, periodo=periodo, turma_disciplina=grade, texto=texto, autor=usuario
        )
    else:
        atual.texto, atual.autor = texto, usuario
        atual.save()
    registrar(
        "parecer.registrado",
        "ParecerDescritivo",
        atual.pk,
        usuario=usuario,
        escola_id=turma.escola_id,
        antes=None if tamanho_antes is None else {"tamanho": tamanho_antes},
        depois={"tamanho": len(texto)},
        contexto=_contexto(
            usuario,
            turma.escola,
            {
                "matricula_id": matricula.pk,
                "periodo_id": periodo.pk,
                "turma_disciplina_id": grade.pk if grade else None,
            },
        ),
        request=request,
    )
    return atual


@transaction.atomic
def registrar_desenvolvimento(usuario, matricula_id, periodo_id, campo, texto, *, request=None):
    campo_validos = [c.value for c in CampoExperiencia]
    if campo not in campo_validos:
        raise ValidationError("Campo de experiências inválido.")
    texto = _texto(texto, MAX_DESENVOLVIMENTO)
    matricula, turma, periodo = _preparar(usuario, matricula_id, periodo_id)
    _exigir_modelo_parecer(turma)
    atual = RegistroDesenvolvimento.objects.filter(
        matricula=matricula, periodo=periodo, campo=campo
    ).first()
    if atual is not None and atual.texto == texto:
        return atual
    tamanho_antes = None if atual is None else len(atual.texto)
    if atual is None:
        atual = RegistroDesenvolvimento.objects.create(
            matricula=matricula, periodo=periodo, campo=campo, texto=texto, autor=usuario
        )
    else:
        atual.texto, atual.autor = texto, usuario
        atual.save()
    registrar(
        "desenvolvimento.registrado",
        "RegistroDesenvolvimento",
        atual.pk,
        usuario=usuario,
        escola_id=turma.escola_id,
        antes=None if tamanho_antes is None else {"tamanho": tamanho_antes},
        depois={"tamanho": len(texto)},
        contexto=_contexto(
            usuario,
            turma.escola,
            {"matricula_id": matricula.pk, "periodo_id": periodo.pk, "campo": campo},
        ),
        request=request,
    )
    return atual


@transaction.atomic
def lancar_conceito(
    usuario, turma_disciplina_id, matricula_id, periodo_id, nivel_id, *, descritor="", request=None
):
    """Lança conceito (modelo de conceito) ou nível de habilidade (modelo de habilidades)."""
    grade = obter_grade(usuario, turma_disciplina_id)
    _exigir_pode_lancar_nota(usuario, grade)
    matricula = _matricula(usuario, matricula_id)
    if matricula.turma_id != grade.turma_id:
        raise ValidationError("A matrícula não pertence a esta disciplina.")
    periodo = _periodo(grade.turma, periodo_id)
    prazos.exigir_lancamento_aberto_turma(usuario, grade.turma, periodo)
    matricula = Matricula.objects.select_for_update().get(pk=matricula.pk)
    prazos.exigir_ano_aberto(matricula)
    if matricula.situacao != Situacao.ATIVA:
        raise ValidationError("A situação da matrícula não permite este lançamento.")
    modelo = modelo_aplicavel(grade)
    if modelo is None or modelo.modalidade not in (Modalidade.CONCEITO, Modalidade.HABILIDADES):
        raise ValidationError("Esta disciplina não usa conceitos nem habilidades.")
    descritor = " ".join(str(descritor or "").split())
    if modelo.modalidade == Modalidade.CONCEITO and descritor:
        raise ValidationError("Modelo de conceito não usa habilidade.")
    if modelo.modalidade == Modalidade.HABILIDADES and not 1 <= len(descritor) <= 120:
        raise ValidationError("Informe a habilidade (até 120 caracteres).")
    try:
        nivel = NivelEscala.objects.get(pk=int(nivel_id), escala_id=modelo.escala_id)
    except (NivelEscala.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError("Nível inválido para a escala do modelo.") from exc
    atual = ConceitoLancado.objects.filter(
        matricula=matricula, turma_disciplina=grade, periodo=periodo, descritor=descritor
    ).first()
    if atual is not None and atual.nivel_id == nivel.pk and atual.modelo_id == modelo.pk:
        return atual
    antes = None if atual is None else {"sigla": atual.nivel.sigla}
    if atual is None:
        atual = ConceitoLancado.objects.create(
            matricula=matricula,
            turma_disciplina=grade,
            periodo=periodo,
            descritor=descritor,
            nivel=nivel,
            modelo=modelo,
        )
    else:
        atual.nivel, atual.modelo = nivel, modelo
        atual.save()
    registrar(
        "conceito.lancado",
        "ConceitoLancado",
        atual.pk,
        usuario=usuario,
        escola_id=grade.turma.escola_id,
        antes=antes,
        depois={"sigla": nivel.sigla},
        contexto=_contexto(
            usuario,
            grade.turma.escola,
            {
                "matricula_id": matricula.pk,
                "periodo_id": periodo.pk,
                "turma_disciplina_id": grade.pk,
                "modelo_id": modelo.pk,
            },
        ),
        request=request,
    )
    return atual


def registros_da_matricula(usuario, matricula_id):
    """Leitura dos registros: administração da escola e professor da turma; senão 404/403."""
    matricula = _matricula(usuario, matricula_id)
    turma = matricula.turma
    papeis = policies.papeis_na_escola(usuario, turma.escola)
    if not (papeis & policies.PAPEIS_SECRETARIA or _professor_da_turma(usuario, turma)):
        raise Http404
    return {
        "pareceres": list(matricula.pareceres.select_related("periodo")),
        "desenvolvimento": list(matricula.desenvolvimento.select_related("periodo")),
        "conceitos": list(matricula.conceitos.select_related("nivel", "periodo")),
    }
