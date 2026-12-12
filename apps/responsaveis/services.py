from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.estudantes import policies as pol_estudantes
from apps.instituicoes import policies
from apps.instituicoes.models import Escola
from apps.matriculas.models import Matricula

from .models import Parentesco, Responsavel, VinculoResponsavel


def _escola_de_atuacao(usuario, estudante, papeis):
    """Escola do estudante (cadastro ou matrícula) onde o usuário tem um dos papéis."""
    ids = {estudante.escola_cadastro_id}
    ids |= set(
        Matricula.objects.filter(estudante=estudante).values_list("turma__escola_id", flat=True)
    )
    for escola in Escola.objects.filter(pk__in=ids).filter(
        pk__in=policies.escolas_acessiveis(usuario)
    ):
        if policies.papeis_na_escola(usuario, escola) & papeis:
            return escola
    raise PermissionDenied


def _contexto(usuario, escola):
    return {"acesso_privilegiado": True} if policies.acesso_privilegiado(usuario, escola) else None


@transaction.atomic
def vincular_responsavel(usuario, estudante_id, nome_completo, parentesco, *, request=None):
    """Cadastra um responsável (se necessário) e o vincula ao estudante. Secretaria ou acima.

    O responsável nasce SEM conta de acesso; a conta é associada à parte, por gestor/admin.
    """
    estudante = pol_estudantes.obter_estudante(usuario, estudante_id)
    escola = _escola_de_atuacao(usuario, estudante, policies.PAPEIS_SECRETARIA)
    nome = " ".join((nome_completo or "").split())
    if not nome or len(nome) > 200:
        raise ValidationError("Nome inválido.")
    if parentesco not in Parentesco.values:
        raise ValidationError("Parentesco inválido.")
    responsavel = Responsavel.objects.create(rede_id=estudante.rede_id, nome_completo=nome)
    vinculo = VinculoResponsavel.objects.create(
        estudante=estudante,
        responsavel=responsavel,
        parentesco=parentesco,
        inicio=timezone.localdate(),
    )
    registrar(
        "responsavel.vinculado",
        "VinculoResponsavel",
        vinculo.pk,
        usuario=usuario,
        escola_id=escola.pk,
        depois={"estudante_id": estudante.pk, "responsavel_id": responsavel.pk},
        contexto=_contexto(usuario, escola),
        request=request,
    )
    return vinculo


@transaction.atomic
def encerrar_vinculo(usuario, vinculo_id, motivo, *, request=None):
    try:
        vinculo = VinculoResponsavel.objects.select_related("estudante").get(
            pk=vinculo_id, estudante__in=pol_estudantes.estudantes_acessiveis(usuario)
        )
    except (VinculoResponsavel.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    escola = _escola_de_atuacao(usuario, vinculo.estudante, policies.PAPEIS_SECRETARIA)
    motivo = " ".join((motivo or "").split())
    if not 5 <= len(motivo) <= 300:
        raise ValidationError("Informe o motivo (5 a 300 caracteres).")
    vinculo = VinculoResponsavel.objects.select_for_update().get(pk=vinculo.pk)
    if vinculo.fim is not None:
        raise ValidationError("O vínculo já foi encerrado.")
    vinculo.fim = max(timezone.localdate(), vinculo.inicio)
    vinculo.motivo_encerramento = motivo
    vinculo.save(update_fields=["fim", "motivo_encerramento"])
    registrar(
        "responsavel.vinculo_encerrado",
        "VinculoResponsavel",
        vinculo.pk,
        usuario=usuario,
        escola_id=escola.pk,
        contexto={"motivo": motivo, **(_contexto(usuario, escola) or {})},
        request=request,
    )
    return vinculo


@transaction.atomic
def associar_conta(usuario, responsavel_id, conta_id, *, request=None):
    """Dá acesso (conta de login) ao responsável. Só gestor/admin, pois expõe dados de menores.

    Exige que o responsável tenha vínculo vigente com estudante de escola onde o usuário
    é gestor/admin; a conta não pode já pertencer a outro responsável nem ter vínculo
    escolar (evita misturar perfis).
    """
    from apps.identidade.models import Usuario

    try:
        responsavel = Responsavel.objects.select_for_update().get(pk=responsavel_id)
    except (Responsavel.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    vinculos = VinculoResponsavel.objects.filter(
        responsavel=responsavel,
        fim__isnull=True,
        estudante__in=pol_estudantes.estudantes_acessiveis(usuario),
    ).select_related("estudante")
    escola = None
    for v in vinculos:
        try:
            escola = _escola_de_atuacao(usuario, v.estudante, policies.PAPEIS_GESTAO)
            break
        except PermissionDenied:
            continue
    if not vinculos.exists():
        raise Http404
    if escola is None:
        raise PermissionDenied
    try:
        conta = Usuario.objects.get(pk=int(conta_id), is_active=True, is_staff=False)
    except (Usuario.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError("Conta inválida.") from exc
    if conta.is_superuser or conta.vinculos.exists() or hasattr(conta, "estudante"):
        raise ValidationError("A conta não pode ter perfil escolar nem ser superusuária.")
    if responsavel.conta_id is not None:
        raise ValidationError("O responsável já tem conta associada.")
    try:
        with transaction.atomic():
            responsavel.conta = conta
            responsavel.save(update_fields=["conta"])
    except IntegrityError as exc:
        raise ValidationError("A conta já está associada a outro responsável.") from exc
    registrar(
        "responsavel.conta_associada",
        "Responsavel",
        responsavel.pk,
        usuario=usuario,
        escola_id=escola.pk,
        depois={"conta_id": conta.pk},
        contexto=_contexto(usuario, escola),
        request=request,
    )
    return responsavel
