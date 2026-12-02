"""Permissão base da API: usuário ativo e, quando exigido, com segundo fator verificado."""

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from apps.identidade import mfa


class AutenticadoComMfa(BasePermission):
    """Falha fechada: sem sessão/token válido → 401; MFA pendente → 403 `mfa_pendente`."""

    def has_permission(self, request, view):
        usuario = request.user
        if not (usuario and usuario.is_authenticated and usuario.is_active):
            return False
        if mfa.pendente(usuario):
            raise PermissionDenied(
                "Conclua a verificação em duas etapas para usar a API.", code="mfa_pendente"
            )
        return True
