"""Camada única de autorização sobre escolas.

Regras:
- Sem vínculo vigente não há acesso, EXCETO superusuário ativo (decisão do responsável
  pelo projeto, 23/11/2026): ele precisa poder resolver problemas em qualquer escola.
  É acesso "break-glass": todo acesso que só existe por ser superusuário é marcado como
  privilegiado e gravado na auditoria (ver `acesso_privilegiado`). `is_staff` sozinho
  NÃO concede acesso a dados escolares (serve só ao admin do Django).
- O id vindo do cliente nunca prova permissão: o objeto é buscado DENTRO do escopo do
  usuário. Fora dele, 404 (não revela que existe). Com vínculo mas papel insuficiente, 403.
"""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404

from apps.identidade import mfa

from .models import Escola, Papel, Vinculo

PAPEIS_GESTAO = frozenset({Papel.ADMIN_REDE, Papel.GESTOR})
PAPEIS_SECRETARIA = frozenset({Papel.ADMIN_REDE, Papel.GESTOR, Papel.SECRETARIA})


def _autenticado(usuario):
    """Autenticado, ativo e, quando exigido, com o segundo fator verificado na sessão.

    Falha fechada: quem precisa de MFA e não o verificou não tem acesso a nada.
    """
    return (
        usuario is not None
        and usuario.is_authenticated
        and usuario.is_active
        and not mfa.pendente(usuario)
    )


def _superusuario(usuario):
    return _autenticado(usuario) and usuario.is_superuser


def vinculos_vigentes(usuario):
    if not _autenticado(usuario):
        return Vinculo.objects.none()
    return Vinculo.objects.vigentes().filter(usuario=usuario)


def escolas_acessiveis(usuario):
    """Escolas que o usuário pode ver: as do vínculo, as da rede (admin) ou todas (superusuário)."""
    if _superusuario(usuario):
        return Escola.objects.all()
    vinculos = vinculos_vigentes(usuario)
    redes_admin = vinculos.filter(papel=Papel.ADMIN_REDE).values("rede_id")
    escolas_vinculo = vinculos.filter(escola__isnull=False).values("escola_id")
    return Escola.objects.filter(Q(rede_id__in=redes_admin) | Q(pk__in=escolas_vinculo))


def papeis_na_escola(usuario, escola):
    """Papéis vigentes do usuário nesta escola (inclui ADMIN_REDE da rede da escola).

    Superusuário tem todos os papéis em qualquer escola.
    """
    if _superusuario(usuario):
        return set(Papel.values)
    return set(
        vinculos_vigentes(usuario)
        .filter(Q(escola=escola) | Q(papel=Papel.ADMIN_REDE, rede_id=escola.rede_id))
        .values_list("papel", flat=True)
    )


def papeis_por_escola(usuario, escolas):
    """{escola_id: papéis vigentes}, igual a `papeis_na_escola` mas em uma única consulta."""
    escolas = list(escolas)
    if _superusuario(usuario):
        return {e.pk: set(Papel.values) for e in escolas}
    por_escola, por_rede = {}, {}
    for papel, escola_id, rede_id in vinculos_vigentes(usuario).values_list(
        "papel", "escola_id", "rede_id"
    ):
        if escola_id is not None:
            por_escola.setdefault(escola_id, set()).add(papel)
        if papel == Papel.ADMIN_REDE:
            por_rede.setdefault(rede_id, set()).add(papel)
    return {e.pk: por_escola.get(e.pk, set()) | por_rede.get(e.rede_id, set()) for e in escolas}


def acesso_privilegiado(usuario, escola):
    """True se o acesso à escola só existe por o usuário ser superusuário.

    Falso se ele também teria acesso por um vínculo comum. Quem chama deve gravar
    auditoria quando for verdadeiro.
    """
    if not _superusuario(usuario):
        return False
    por_vinculo = vinculos_vigentes(usuario).filter(
        Q(escola=escola) | Q(papel=Papel.ADMIN_REDE, rede_id=escola.rede_id)
    )
    return not por_vinculo.exists()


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
