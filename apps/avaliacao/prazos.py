"""Travas de lançamento: período fechado, prazo vencido e ano fechado.

Fica separado de `services` para ser chamado por todos os caminhos de escrita de nota.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.estrutura_academica.models import Turma
from apps.instituicoes import policies

from .models import EstadoFechamento, FechamentoPeriodo, ResultadoFinal


def travar_turma(turma_id):
    """Serializa fechamento e lançamento por turma (deve estar numa transação)."""
    return Turma.objects.select_for_update().get(pk=turma_id)


@transaction.atomic
def exigir_lancamento_aberto(usuario, grade, periodo):
    """Recusa lançar se o período está fechado na turma ou o prazo venceu.

    Passado o prazo, só a gestão (gestor/administrador) ainda lança.
    """
    travar_turma(grade.turma_id)
    if FechamentoPeriodo.objects.filter(
        turma_id=grade.turma_id, periodo=periodo, estado=EstadoFechamento.FECHADO
    ).exists():
        raise ValidationError("O período está fechado para esta turma.")
    prazo = periodo.prazo_lancamento
    if prazo and timezone.localdate() > prazo:
        papeis = policies.papeis_na_escola(usuario, grade.turma.escola)
        if not papeis & policies.PAPEIS_GESTAO:
            raise ValidationError("O prazo de lançamento deste período terminou.")


def exigir_ano_aberto(matricula):
    """Recusa alterar uma matrícula cujo ano da turma já foi fechado."""
    if ResultadoFinal.objects.filter(matricula=matricula).exists():
        raise ValidationError("O ano desta matrícula já foi fechado; reabra o ano.")
