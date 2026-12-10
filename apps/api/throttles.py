"""Limites de requisição da API que identificam o cliente pelo IP já validado
(`apps.auditoria.ip`), em vez de ler `X-Forwarded-For` por conta própria."""

from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from apps.auditoria.ip import ip_do_cliente


class _IpValidado:
    def get_ident(self, request):
        return ip_do_cliente(request) or "desconhecido"


class AnonimoPorIp(_IpValidado, AnonRateThrottle):
    pass


class UsuarioPorIp(_IpValidado, UserRateThrottle):
    pass
