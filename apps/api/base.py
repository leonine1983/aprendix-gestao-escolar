from rest_framework.views import APIView

from .permissions import AutenticadoComMfa


class ApiView(APIView):
    """Base de toda view autenticada: exige MFA e nunca permite cache de dados pessoais."""

    permission_classes = [AutenticadoComMfa]

    def finalize_response(self, request, response, *args, **kwargs):
        resposta = super().finalize_response(request, response, *args, **kwargs)
        resposta["Cache-Control"] = "no-store"
        return resposta
