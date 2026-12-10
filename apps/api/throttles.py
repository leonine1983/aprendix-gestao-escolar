"""Limites de requisição da API que identificam o cliente pelo IP já validado
(`apps.auditoria.ip`), em vez de ler `X-Forwarded-For` por conta própria."""

import logging

from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from apps.auditoria.ip import ip_do_cliente

logger = logging.getLogger(__name__)


class _IpValidado:
    def get_ident(self, request):
        return ip_do_cliente(request) or "desconhecido"

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception:  # cache indisponível: falha aberta, com erro no log (contador.py)
            logger.error("Cache indisponível; limite da API não aplicado", exc_info=True)
            return True


class AnonimoPorIp(_IpValidado, AnonRateThrottle):
    pass


class UsuarioPorIp(_IpValidado, UserRateThrottle):
    pass
