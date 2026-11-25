"""Dia letivo: segunda a sexta, salvo feriado/recesso; fim de semana só com dia letivo extra.

Eventos da escola somam-se aos da rede. "Dia letivo extra" vence feriado e fim de semana.
"""

from django.db.models import Q

from .models import EventoCalendario, TipoEvento


def e_dia_letivo(escola, data):
    eventos = EventoCalendario.objects.filter(rede_id=escola.rede_id, data=data).filter(
        Q(escola__isnull=True) | Q(escola=escola)
    )
    tipos = set(eventos.values_list("tipo", flat=True))
    if TipoEvento.SABADO_LETIVO in tipos:
        return True
    if tipos & {TipoEvento.FERIADO, TipoEvento.RECESSO}:
        return False
    return data.weekday() < 5
