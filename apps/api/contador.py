"""Contador de janela fixa sobre o cache do Django (Redis em produção).

`add` + `incr` são atômicos no Redis. Se a chave expirar entre as duas chamadas (corrida
rara), recomeça em 1. Se o cache estiver INDISPONÍVEL, o contador devolve None e quem chama
deixa a requisição passar (falha aberta) e registra o erro: um Redis fora do ar não derruba a
plataforma. Compromisso consciente: durante a queda os limites de requisição não valem
(login e matrícula usam o banco, não este contador). O alerta deve vir do log de erro.
"""

import logging

from django.core.cache import cache

logger = logging.getLogger(__name__)


def contar(chave, janela):
    """Incrementa e devolve o total da janela, ou None se o cache falhou."""
    try:
        cache.add(chave, 0, timeout=janela + 1)
        try:
            return cache.incr(chave)
        except ValueError:  # a chave expirou entre add e incr
            cache.add(chave, 1, timeout=janela + 1)
            return 1
    except Exception:
        logger.error("Cache indisponível; limite de requisições não aplicado", exc_info=True)
        return None
