"""Verificações de saúde para balanceador e monitoramento.

Não expõem versões, nomes de servidor nem detalhes de erro.
"""

import logging

from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)


@require_GET
def vivo(request):
    """O processo responde."""
    return JsonResponse({"status": "ok"})


@require_GET
def pronto(request):
    """O processo responde e o banco está acessível."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        logger.exception("Falha na verificação de prontidão do banco")
        return JsonResponse({"status": "indisponivel"}, status=503)
    return JsonResponse({"status": "ok"})
