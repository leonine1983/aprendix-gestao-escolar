"""IP do cliente, com proxy confiável declarado.

Regra: só se acredita em `X-Forwarded-For` quando a conexão direta (`REMOTE_ADDR`) vem de uma
rede listada em `PROXIES_CONFIAVEIS`. Nesse caso a cadeia é percorrida DA DIREITA para a
esquerda, pulando endereços de proxies confiáveis; o primeiro endereço que não é de proxy
confiável é o cliente. Tudo à esquerda dele é informado pelo próprio cliente e é ignorado
(um atacante só consegue acrescentar endereços à esquerda). Sem proxies configurados,
cabeçalho malformado ou conexão direta de fora da lista: vale `REMOTE_ADDR`.

Um único ponto para auditoria, login, OAuth e limite da API: não há outra leitura de IP.
"""

import ipaddress
from functools import lru_cache

from django.conf import settings

from config.env import redes_confiaveis

MAX_SALTOS = 20  # cadeias maiores que isso são anômalas; não se anda além


@lru_cache(maxsize=8)
def _redes(valores):
    return redes_confiaveis(valores)


def _como_ip(texto):
    try:
        ip = ipaddress.ip_address(texto.strip())
    except ValueError:
        return None
    return ip.ipv4_mapped if getattr(ip, "ipv4_mapped", None) else ip


def _confiavel(ip, redes):
    return any(ip in r for r in redes)  # famílias diferentes dão False


def ip_do_cliente(request):
    """IP do cliente como texto, ou None se não houver (ex.: sem requisição)."""
    if request is None:
        return None
    remoto = request.META.get("REMOTE_ADDR") or None
    redes = _redes(tuple(getattr(settings, "PROXIES_CONFIAVEIS", ())))
    ip_remoto = _como_ip(remoto) if remoto else None
    if not redes or ip_remoto is None or not _confiavel(ip_remoto, redes):
        return remoto
    cabecalho = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if not cabecalho:
        return remoto
    atual = str(ip_remoto)
    for parte in reversed(cabecalho.split(",")[-MAX_SALTOS:]):
        ip = _como_ip(parte)
        if ip is None:  # lixo na cadeia: não se confia em nada além do último salto válido
            return atual
        if not _confiavel(ip, redes):
            return str(ip)
        atual = str(ip)
    return atual
