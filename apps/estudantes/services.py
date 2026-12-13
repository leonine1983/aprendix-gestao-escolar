from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.instituicoes import policies

from . import policies as pol_estudantes
from .models import Estudante


@transaction.atomic
def cadastrar_estudante(usuario, escola_id, nome_completo, data_nascimento, *, request=None):
    """Cadastra um estudante na escola. Exige secretaria, gestor ou administrador da rede."""
    escola = policies.obter_escola(usuario, escola_id)
    policies.exigir_papel(usuario, escola, policies.PAPEIS_SECRETARIA)

    nome = " ".join((nome_completo or "").split())
    if not nome or len(nome) > 200:
        raise ValidationError("Nome inválido.")
    if data_nascimento is None or data_nascimento >= timezone.localdate():
        raise ValidationError("Data de nascimento inválida.")

    try:
        with transaction.atomic():
            estudante = Estudante.objects.create(
                rede_id=escola.rede_id,
                escola_cadastro=escola,
                nome_completo=nome,
                data_nascimento=data_nascimento,
            )
    except IntegrityError as exc:
        raise ValidationError("Já existe estudante com este nome e data de nascimento.") from exc
    # Auditoria sem o nome: identifica pelo id (minimização de dados pessoais de menores).
    registrar(
        "estudante.cadastrado",
        "Estudante",
        estudante.pk,
        usuario=usuario,
        escola_id=escola.pk,
        contexto={"acesso_privilegiado": True}
        if policies.acesso_privilegiado(usuario, escola)
        else None,
        request=request,
    )
    return estudante


@transaction.atomic
def associar_conta_aluno(usuario, estudante_id, conta_id, *, request=None):
    """Dá ao próprio estudante uma conta de login. Só gestor da escola ou administrador da rede.

    A conta não pode ser superusuária, de equipe, ter vínculo escolar, ser de responsável nem
    pertencer a outro estudante (um perfil por conta, para não misturar permissões).
    """
    from apps.identidade.models import Usuario

    estudante = pol_estudantes.obter_estudante(usuario, estudante_id)
    escola = None
    for candidata in (estudante.escola_cadastro,):
        if policies.papeis_na_escola(usuario, candidata) & policies.PAPEIS_GESTAO:
            escola = candidata
    if escola is None:
        raise PermissionDenied
    try:
        conta = Usuario.objects.get(pk=int(conta_id), is_active=True, is_staff=False)
    except (Usuario.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError("Conta inválida.") from exc
    if conta.is_superuser or conta.vinculos.exists() or hasattr(conta, "responsavel"):
        raise ValidationError("A conta não pode ter outro perfil nem ser superusuária.")
    estudante = Estudante.objects.select_for_update().get(pk=estudante.pk)
    if estudante.conta_id is not None:
        raise ValidationError("O estudante já tem conta associada.")
    try:
        with transaction.atomic():
            estudante.conta = conta
            estudante.save(update_fields=["conta"])
    except IntegrityError as exc:
        raise ValidationError("A conta já está associada a outro estudante.") from exc
    registrar(
        "estudante.conta_associada",
        "Estudante",
        estudante.pk,
        usuario=usuario,
        escola_id=escola.pk,
        depois={"conta_id": conta.pk},
        contexto={"acesso_privilegiado": True}
        if policies.acesso_privilegiado(usuario, escola)
        else None,
        request=request,
    )
    return estudante


@transaction.atomic
def desassociar_conta_aluno(usuario, estudante_id, *, request=None):
    """Retira o acesso do aluno (a conta é preservada, sem perfil)."""
    estudante = pol_estudantes.obter_estudante(usuario, estudante_id)
    escola = estudante.escola_cadastro
    if not policies.papeis_na_escola(usuario, escola) & policies.PAPEIS_GESTAO:
        raise PermissionDenied
    estudante = Estudante.objects.select_for_update().get(pk=estudante.pk)
    if estudante.conta_id is None:
        raise ValidationError("O estudante não tem conta associada.")
    antes = estudante.conta_id
    estudante.conta = None
    estudante.save(update_fields=["conta"])
    registrar(
        "estudante.conta_removida",
        "Estudante",
        estudante.pk,
        usuario=usuario,
        escola_id=escola.pk,
        antes={"conta_id": antes},
        contexto={"acesso_privilegiado": True}
        if policies.acesso_privilegiado(usuario, escola)
        else None,
        request=request,
    )
    return estudante


def gerar_ativacao_aluno(usuario, estudante_id, *, request=None, via=None):
    """Caminho do link de ativação da conta do aluno (só gestão). O token não é auditado."""
    from apps.identidade.ativacao import caminho_de_ativacao

    estudante = pol_estudantes.obter_estudante(usuario, estudante_id)
    escola = estudante.escola_cadastro
    if not policies.papeis_na_escola(usuario, escola) & policies.PAPEIS_GESTAO:
        raise PermissionDenied
    if estudante.conta_id is None:
        raise ValidationError("O estudante não tem conta associada.")
    registrar(
        "estudante.ativacao_gerada",
        "Estudante",
        estudante.pk,
        usuario=usuario,
        escola_id=escola.pk,
        contexto={
            **(
                {"acesso_privilegiado": True}
                if policies.acesso_privilegiado(usuario, escola)
                else {}
            ),
            **({"via": via} if via else {}),
        }
        or None,
        request=request,
    )
    return caminho_de_ativacao(estudante.conta)
