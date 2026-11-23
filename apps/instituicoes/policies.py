"""Camada única de autorização sobre escolas.

Regras:
- Sem vínculo vigente não há acesso. `is_superuser`/`is_staff` NÃO concedem acesso a
  dados escolares (servem só ao admin do Django).
- O id vindo do cliente nunca prova permissão: o objeto é buscado DENTRO do escopo do
  usuário. Fora dele, 404 (não revela que existe). Com vínculo mas papel insuficiente, 403.
"""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404

from .models import Escola, Papel, Vinculo

PAPEIS_GESTAO = frozenset({Papel.ADMIN_REDE, Papel.GESTOR})


def _autenticado(usuario):
    return usuario is not None and usuario.is_authenticated and usuario.is_active


def vinculos_vigentes(usuario):
    if not _autenticado(usuario):
        return Vinculo.objects.none()
    return Vinculo.objects.vigentes().filter(usuario=usuario)


def escolas_acessiveis(usuario):
    """Escolas que o usuário pode ver: as do vínculo e, para admin de rede, as da rede."""
    vinculos = vinculos_vigentes(usuario)
    redes_admin = vinculos.filter(papel=Papel.ADMIN_REDE).values("rede_id")
    escolas_vinculo = vinculos.filter(escola__isnull=False).values("escola_id")
    return Escola.objects.filter(Q(rede_id__in=redes_admin) | Q(pk__in=escolas_vinculo))


def papeis_na_escola(usuario, escola):
    """Papéis vigentes do usuário nesta escola (inclui ADMIN_REDE da rede da escola)."""
    return set(
        vinculos_vigentes(usuario)
        .filter(Q(escola=escola) | Q(papel=Papel.ADMIN_REDE, rede_id=escola.rede_id))
        .values_list("papel", flat=True)
    )


def obter_escola(usuario, pk):
    """Busca a escola dentro do escopo. 404 se não houver acesso."""
    try:
        return escolas_acessiveis(usuario).get(pk=pk)
    except (Escola.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc


def exigir_papel(usuario, escola, papeis):
    """Exige que o usuário tenha ao menos um dos papéis na escola, senão 403."""
    if not papeis_na_escola(usuario, escola) & set(papeis):
        raise PermissionDenied
