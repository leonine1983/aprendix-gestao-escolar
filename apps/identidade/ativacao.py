"""Ativação de conta (definir a primeira senha) por link de uso único.

O token é o do Django para redefinição de senha, com sal próprio: expira (PASSWORD_RESET_TIMEOUT)
e deixa de valer assim que a senha é definida ou o usuário entra, porque o hash do token inclui a
senha e o último login. Nada é guardado no banco e o token nunca vai para a auditoria.
"""

from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from .models import Usuario


class _Gerador(PasswordResetTokenGenerator):
    key_salt = "aprendix.identidade.ativacao"


gerador = _Gerador()


def caminho_de_ativacao(usuario):
    uid = urlsafe_base64_encode(force_bytes(usuario.pk))
    return reverse("identidade:ativar", args=[uid, gerador.make_token(usuario)])


def usuario_do_link(uidb64, token):
    """Usuário ativo se o link for válido; None em qualquer outro caso (sem distinguir o motivo)."""
    try:
        usuario = Usuario.objects.get(pk=int(urlsafe_base64_decode(uidb64)), is_active=True)
    except (Usuario.DoesNotExist, ValueError, TypeError, OverflowError):
        return None
    return usuario if gerador.check_token(usuario, token) else None
