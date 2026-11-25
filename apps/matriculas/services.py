"""Operações de matrícula. Toda regra é validada aqui e protegida no banco."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import Turma
from apps.estudantes import policies as pol_estudantes
from apps.instituicoes import policies

from .models import Matricula, Situacao

ENCERRAMENTOS = (Situacao.TRANSFERIDA, Situacao.CANCELADA, Situacao.CONCLUIDA)
MOTIVO_OBRIGATORIO = (Situacao.TRANSFERIDA, Situacao.CANCELADA)


def _contexto(usuario, escola):
    return {"acesso_privilegiado": True} if policies.acesso_privilegiado(usuario, escola) else None


@transaction.atomic
def matricular(usuario, estudante_id, turma_id, *, data_inicio=None, request=None):
    """Matricula o estudante na turma.

    Regras: turma e estudante dentro do escopo do usuário (404 fora), papel de secretaria
    ou acima, turma não encerrada, estudante da mesma rede, sem outra matrícula ativa no
    mesmo ano letivo e com vaga. A turma é travada (`select_for_update`) para que duas
    matrículas simultâneas não ultrapassem as vagas.
    """
    try:
        turma = Turma.objects.select_related("escola").get(
            pk=turma_id, escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Turma.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    policies.exigir_papel(usuario, turma.escola, policies.PAPEIS_SECRETARIA)
    estudante = pol_estudantes.obter_estudante(usuario, estudante_id)

    turma = Turma.objects.select_for_update().get(pk=turma.pk)
    if turma.encerrada:
        raise ValidationError("Turma encerrada.")
    if estudante.rede_id != turma.escola.rede_id:
        raise Http404
    if Matricula.objects.filter(
        estudante=estudante, ano_letivo_id=turma.ano_letivo_id, situacao=Situacao.ATIVA
    ).exists():
        raise ValidationError("O estudante já tem matrícula ativa neste ano letivo.")
    ocupadas = turma.matriculas.filter(situacao=Situacao.ATIVA).count()
    if ocupadas >= turma.vagas:
        raise ValidationError("Turma sem vagas.")

    try:
        with transaction.atomic():
            matricula = Matricula.objects.create(
                estudante=estudante,
                turma=turma,
                data_inicio=data_inicio or timezone.localdate(),
            )
    except IntegrityError as exc:  # corrida que escapou das verificações acima
        raise ValidationError("O estudante já tem matrícula ativa neste ano letivo.") from exc
    registrar(
        "matricula.criada",
        "Matricula",
        matricula.pk,
        usuario=usuario,
        escola_id=turma.escola_id,
        depois={"estudante_id": estudante.pk, "turma_id": turma.pk},
        contexto=_contexto(usuario, turma.escola),
        request=request,
    )
    return matricula


@transaction.atomic
def encerrar_matricula(usuario, matricula_id, situacao, motivo="", *, request=None):
    """Encerra uma matrícula ativa (transferência, cancelamento ou conclusão)."""
    try:
        matricula = Matricula.objects.select_related("turma__escola").get(
            pk=matricula_id, turma__escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    escola = matricula.turma.escola
    policies.exigir_papel(usuario, escola, policies.PAPEIS_SECRETARIA)
    if situacao not in ENCERRAMENTOS:
        raise ValidationError("Situação de encerramento inválida.")
    motivo = " ".join((motivo or "").split())
    if situacao in MOTIVO_OBRIGATORIO and len(motivo) < 5:
        raise ValidationError("Informe o motivo.")
    if len(motivo) > 300:
        raise ValidationError("Motivo longo demais.")

    matricula = Matricula.objects.select_for_update().get(pk=matricula.pk)
    if matricula.situacao != Situacao.ATIVA:
        raise ValidationError("A matrícula já foi encerrada.")
    antes = {"situacao": matricula.situacao}
    matricula.situacao = situacao
    matricula.data_fim = max(timezone.localdate(), matricula.data_inicio)
    matricula.motivo_encerramento = motivo
    matricula.save(update_fields=["situacao", "data_fim", "motivo_encerramento"])
    registrar(
        "matricula.encerrada",
        "Matricula",
        matricula.pk,
        usuario=usuario,
        escola_id=escola.pk,
        antes=antes,
        depois={"situacao": matricula.situacao},
        contexto={"motivo": motivo, **(_contexto(usuario, escola) or {})},
        request=request,
    )
    return matricula
