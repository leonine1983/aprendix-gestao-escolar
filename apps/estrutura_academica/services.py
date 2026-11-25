from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.auditoria.services import registrar
from apps.instituicoes import policies
from apps.instituicoes.models import Papel, Vinculo

from .models import EventoCalendario, TipoEvento, TurmaDisciplina


def _contexto(usuario, escola):
    return {"acesso_privilegiado": True} if policies.acesso_privilegiado(usuario, escola) else {}


@transaction.atomic
def atribuir_professor(usuario, turma_disciplina_id, professor_id, *, request=None):
    """Atribui (ou, com `professor_id=None`, remove) o professor de uma disciplina da turma.

    Exige gestor ou administrador da rede. O professor precisa ter vínculo vigente de
    professor NA escola da turma.
    """
    try:
        grade = TurmaDisciplina.objects.select_related("turma__escola").get(
            pk=turma_disciplina_id, turma__escola__in=policies.escolas_acessiveis(usuario)
        )
    except (TurmaDisciplina.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    escola = grade.turma.escola
    policies.exigir_papel(usuario, escola, policies.PAPEIS_GESTAO)

    if professor_id is not None:
        valido = (
            Vinculo.objects.vigentes()
            .filter(usuario_id=professor_id, papel=Papel.PROFESSOR, escola=escola)
            .exists()
            if isinstance(professor_id, int) and not isinstance(professor_id, bool)
            else False
        )
        if not valido:
            raise ValidationError("O professor não tem vínculo vigente nesta escola.")

    grade = TurmaDisciplina.objects.select_for_update().get(pk=grade.pk)
    antes = {"professor_id": grade.professor_id}
    grade.professor_id = professor_id
    grade.save(update_fields=["professor"])
    registrar(
        "grade.professor_atribuido",
        "TurmaDisciplina",
        grade.pk,
        usuario=usuario,
        escola_id=escola.pk,
        antes=antes,
        depois={"professor_id": professor_id},
        contexto=_contexto(usuario, escola),
        request=request,
    )
    return grade


@transaction.atomic
def criar_evento(usuario, escola_id, data, tipo, descricao="", *, request=None):
    """Cria evento do calendário para a escola. Exige gestor ou administrador da rede."""
    escola = policies.obter_escola(usuario, escola_id)
    policies.exigir_papel(usuario, escola, policies.PAPEIS_GESTAO)
    if tipo not in TipoEvento.values or data is None:
        raise ValidationError("Evento inválido.")
    descricao = " ".join((descricao or "").split())[:150]
    try:
        with transaction.atomic():
            evento = EventoCalendario.objects.create(
                rede_id=escola.rede_id, escola=escola, data=data, tipo=tipo, descricao=descricao
            )
    except IntegrityError as exc:
        raise ValidationError("Já existe este evento nesta data.") from exc
    registrar(
        "calendario.evento_criado",
        "EventoCalendario",
        evento.pk,
        usuario=usuario,
        escola_id=escola.pk,
        depois={"data": data.isoformat(), "tipo": tipo},
        contexto=_contexto(usuario, escola),
        request=request,
    )
    return evento
