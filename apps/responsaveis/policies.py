"""Acesso do responsável: só aos estudantes com vínculo vigente (e conta ativa)."""

from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from apps.estudantes.models import Estudante


def estudantes_do_responsavel(usuario):
    if usuario is None or not usuario.is_authenticated or not usuario.is_active:
        return Estudante.objects.none()
    hoje = timezone.localdate()
    return Estudante.objects.filter(
        Q(vinculos_responsavel__fim__isnull=True) | Q(vinculos_responsavel__fim__gte=hoje),
        vinculos_responsavel__responsavel__conta=usuario,
        vinculos_responsavel__inicio__lte=hoje,
    ).distinct()


def obter_estudante_do_responsavel(usuario, estudante_id):
    try:
        return estudantes_do_responsavel(usuario).get(pk=estudante_id)
    except (Estudante.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
