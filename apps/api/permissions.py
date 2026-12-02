"""Permissão base da API: usuário ativo, MFA verificado (sessão) ou escopo do token."""

from oauth2_provider.models import get_access_token_model
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from apps.identidade import mfa


class AutenticadoComMfa(BasePermission):
    """Falha fechada: sem sessão/token válido → 401; MFA pendente → 403 `mfa_pendente`."""

    def has_permission(self, request, view):
        usuario = request.user
        if not (usuario and usuario.is_authenticated and usuario.is_active):
            return False
        token = request.auth
        if isinstance(token, get_access_token_model()):
            # O MFA foi exigido na emissão (tela de autorização). O escopo do token só
            # restringe: cada view declara o seu; sem declaração, token nunca basta.
            escopo = getattr(view, "escopo_oauth", None)
            if escopo is None or not token.is_valid([escopo]):
                raise PermissionDenied("Escopo insuficiente.", code="escopo_insuficiente")
            return True
        if mfa.pendente(usuario):
            raise PermissionDenied(
                "Conclua a verificação em duas etapas para usar a API.", code="mfa_pendente"
            )
        return True
