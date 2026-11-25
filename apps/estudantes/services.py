from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.instituicoes import policies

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
