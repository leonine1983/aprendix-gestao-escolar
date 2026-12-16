"""Regras de MFA (TOTP, via django-otp).

Quem precisa de MFA: superusuário, `is_staff` e quem as regras registradas indicarem
(ex.: papéis administrativos, registrados por `instituicoes`; a dependência aponta de
`instituicoes` para `identidade`, nunca o contrário).

Falha fechada: se não for possível provar que a sessão foi verificada, é como se não
tivesse sido. Um objeto de usuário sem `is_verified` (fora do ciclo de requisição)
conta como NÃO verificado.
"""

from django_otp import user_has_device

_regras = []
_regras_sem_email = []


def registrar_regra(regra):
    """Registra `regra(usuario) -> bool` que indica quem precisa de MFA."""
    if regra not in _regras:
        _regras.append(regra)


def registrar_regra_sem_email(regra):
    """Registra `regra(usuario) -> bool`: quem NÃO pode recuperar o MFA só com o e-mail."""
    if regra not in _regras_sem_email:
        _regras_sem_email.append(regra)


def _ativo(usuario):
    return usuario is not None and usuario.is_authenticated and usuario.is_active


def exige_mfa(usuario):
    if not _ativo(usuario):
        return False
    if usuario.is_superuser or usuario.is_staff:
        return True
    return any(regra(usuario) for regra in _regras)


def pode_recuperar_por_email(usuario):
    """Contas de maior poder só pelo suporte: senha + e-mail não bastam para trocar o fator."""
    if not _ativo(usuario) or usuario.is_superuser or usuario.is_staff:
        return False
    return not any(regra(usuario) for regra in _regras_sem_email)


def verificado(usuario):
    """A sessão atual passou pela verificação do segundo fator."""
    funcao = getattr(usuario, "is_verified", None)
    return bool(funcao()) if callable(funcao) else False


def pendente(usuario):
    """Precisa de MFA e ainda não foi verificado nesta sessão."""
    return exige_mfa(usuario) and not verificado(usuario)


def tem_dispositivo(usuario):
    return user_has_device(usuario)
