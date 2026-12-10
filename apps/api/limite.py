"""Limite de requisições dos endpoints de token do OAuth (janela fixa por IP e endpoint).

O IP vem de `apps.auditoria.ip` (proxy confiável declarado). O contador usa o cache do
Django: Redis compartilhado em produção (`REDIS_URL`), memória do processo em desenvolvimento.
Cache indisponível = falha aberta com erro no log (ver `contador.py`).
"""

import time

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from apps.auditoria.ip import ip_do_cliente

from .contador import contar

_JANELAS = {"sec": 1, "min": 60, "hour": 3600}


def _taxa():
    quantidade, _, unidade = str(settings.OAUTH_LIMITE_TOKEN).partition("/")
    return int(quantidade), _JANELAS[unidade]


def limitado(view, nome):
    """Envolve a view do OAuth; acima do limite responde 429 sem executá-la."""

    @csrf_exempt  # os endpoints de token do OAuth não usam cookie nem CSRF
    def envolvida(request, *args, **kwargs):
        maximo, janela = _taxa()
        agora = int(time.time())
        chave = f"oauth-limite:{nome}:{ip_do_cliente(request) or ''}:{agora // janela}"
        total = contar(chave, janela)
        if total is not None and total > maximo:
            resposta = JsonResponse(
                {
                    "codigo": "limite_excedido",
                    "mensagem": "Muitas requisições. Tente novamente em instantes.",
                    "detalhes": None,
                },
                status=429,
            )
            resposta["Retry-After"] = str(janela - agora % janela)
            resposta["Cache-Control"] = "no-store"
            return resposta
        return view(request, *args, **kwargs)

    return envolvida
