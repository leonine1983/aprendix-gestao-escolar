"""Aplicativos (OAuth) autorizados pela pessoa: listar e revogar o acesso de cada um.

Revogar apaga os tokens de acesso e revoga os de renovação daquele aplicativo para aquela
conta; o app perde o acesso na hora (o token de acesso some do banco). Só a própria conta mexe
nos próprios aplicativos; outro aplicativo ou conta alheia é 404. A auditoria guarda só ids.
"""

from django.db import transaction
from django.http import Http404
from django.utils import timezone
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_refresh_token_model,
)

from apps.auditoria.services import registrar


def _ids_ativos(usuario):
    agora = timezone.now()
    acessos = get_access_token_model().objects.filter(user=usuario, expires__gt=agora)
    renovacoes = get_refresh_token_model().objects.filter(user=usuario, revoked__isnull=True)
    return set(acessos.values_list("application_id", flat=True)) | set(
        renovacoes.values_list("application_id", flat=True)
    )


def aplicativos_do_usuario(usuario):
    """Aplicativos com acesso ativo (token de acesso válido ou renovação não revogada)."""
    Aplicativo = get_application_model()
    return Aplicativo.objects.filter(pk__in=_ids_ativos(usuario)).order_by("name", "pk")


def revogar_aplicativo(usuario, aplicativo_id, *, request=None):
    """Revoga todo o acesso do aplicativo à conta. Devolve quantas credenciais foram revogadas."""
    try:
        aplicativo = aplicativos_do_usuario(usuario).get(pk=int(aplicativo_id))
    except (aplicativos_do_usuario(usuario).model.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    with transaction.atomic():
        acessos = get_access_token_model().objects.filter(user=usuario, application=aplicativo)
        renovacoes = get_refresh_token_model().objects.filter(
            user=usuario, application=aplicativo, revoked__isnull=True
        )
        total = renovacoes.update(revoked=timezone.now()) + acessos.count()
        acessos.delete()
        # Uma renovação em andamento pode ter gravado outro enquanto a primeira passagem
        # esperava a trava; um comando novo o enxerga.
        total += renovacoes.update(revoked=timezone.now())
        registrar(
            "aplicativo.revogado",
            "Aplicativo",
            aplicativo.pk,
            usuario=usuario,
            contexto={"credenciais_revogadas": total},
            request=request,
        )
    return total
