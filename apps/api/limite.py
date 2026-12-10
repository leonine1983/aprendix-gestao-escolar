"""Limite de requisições dos endpoints de token do OAuth (janela fixa por IP e endpoint).

O IP é só `REMOTE_ADDR` (sem confiar em cabeçalhos). Atrás de proxy todos os clientes
compartilham o IP até a configuração de proxy confiável (Fase 10), então o valor padrão é
folgado. O contador usa o cache do Django: por processo com `LocMemCache`; em produção com
vários processos é preciso um cache compartilhado (Fase 10).
"""

import time

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from apps.auditoria.ip import ip_do_cliente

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
        cache.add(chave, 0, timeout=janela + 1)
        if cache.incr(chave) > maximo:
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
