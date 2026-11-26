"""Autorização no nível da rede (anos letivos e seus períodos).

Ano letivo pertence à rede. Ver: qualquer vínculo vigente na rede (ou superusuário);
fora dela, 404. Configurar: administrador da rede (ou superusuário), senão 403.
"""

from django.core.exceptions import PermissionDenied
from django.http import Http404

from apps.instituicoes import policies
from apps.instituicoes.models import Papel

from .models import AnoLetivo


def _redes_visiveis(usuario):
    return policies.vinculos_vigentes(usuario).values("rede_id")


def anos_letivos_acessiveis(usuario):
    if policies._superusuario(usuario):  # noqa: SLF001
        return AnoLetivo.objects.all()
    return AnoLetivo.objects.filter(rede_id__in=_redes_visiveis(usuario))


def obter_ano_letivo(usuario, pk):
    try:
        return anos_letivos_acessiveis(usuario).get(pk=pk)
    except (AnoLetivo.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc


def e_admin_da_rede(usuario, rede_id):
    return (
        policies.vinculos_vigentes(usuario).filter(papel=Papel.ADMIN_REDE, rede_id=rede_id).exists()
    )


def exigir_admin_da_rede(usuario, ano):
    if policies._superusuario(usuario) or e_admin_da_rede(usuario, ano.rede_id):  # noqa: SLF001
        return
    raise PermissionDenied


def privilegiado(usuario, ano):
    """True se o acesso só existe por ser superusuário (deve ir para a auditoria)."""
    return policies._superusuario(usuario) and not e_admin_da_rede(usuario, ano.rede_id)  # noqa: SLF001
