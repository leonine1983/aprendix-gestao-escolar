from django.core.exceptions import ValidationError
from django.db import transaction

from apps.auditoria.services import registrar

from . import policies
from .models import Escola


@transaction.atomic
def renomear_escola(usuario, escola_id, novo_nome, *, request=None):
    """Renomeia a escola. Exige gestor ou administrador da rede; grava auditoria."""
    escola = policies.obter_escola(usuario, escola_id)
    policies.exigir_papel(usuario, escola, policies.PAPEIS_GESTAO)

    novo_nome = (novo_nome or "").strip()
    if not novo_nome or len(novo_nome) > 200:
        raise ValidationError("Nome inválido.")

    # Trava a linha para que duas alterações simultâneas não se sobreponham em silêncio.
    escola = Escola.objects.select_for_update().get(pk=escola.pk)
    privilegiado = policies.acesso_privilegiado(usuario, escola)
    antes = {"nome": escola.nome}
    escola.nome = novo_nome
    escola.save(update_fields=["nome"])
    registrar(
        "escola.renomeada",
        "Escola",
        escola.pk,
        usuario=usuario,
        escola_id=escola.pk,
        antes=antes,
        depois={"nome": escola.nome},
        contexto={"acesso_privilegiado": True} if privilegiado else None,
        request=request,
    )
    return escola
