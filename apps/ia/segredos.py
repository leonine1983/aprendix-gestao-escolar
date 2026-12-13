"""Cifra de segredos guardados no banco (hoje: a chave da API de IA).

Fernet (AES-128-CBC + HMAC) com chave mestra FORA do banco: `SEGREDOS_CHAVES` (lista separada por
vírgula; a primeira cifra, todas decifram — permite rotação). Sem chave mestra, não se guarda
segredo no banco (a chave continua podendo vir da variável de ambiente).
"""

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings


class SegredoIndisponivel(Exception):
    """Sem chave mestra válida, ou o texto não pôde ser decifrado. Mensagem fixa, sem detalhes."""


def _fernet():
    chaves = [c.strip() for c in getattr(settings, "SEGREDOS_CHAVES", []) if c.strip()]
    if not chaves:
        raise SegredoIndisponivel("SEGREDOS_CHAVES não configurada.")
    try:
        return MultiFernet([Fernet(c.encode()) for c in chaves])
    except (ValueError, TypeError):
        raise SegredoIndisponivel("SEGREDOS_CHAVES inválida.") from None


def disponivel():
    try:
        _fernet()
    except SegredoIndisponivel:
        return False
    return True


def cifrar(texto):
    return _fernet().encrypt(texto.encode()).decode()


def decifrar(cifrado):
    try:
        return _fernet().decrypt(cifrado.encode()).decode()
    except (InvalidToken, ValueError):
        raise SegredoIndisponivel("Segredo ilegível com as chaves atuais.") from None
