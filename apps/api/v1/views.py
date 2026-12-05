from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.api.aplicativos import aplicativos_do_usuario, revogar_aplicativo
from apps.api.base import ApiView
from apps.instituicoes import policies

from .serializers import (
    AplicativoAutorizadoSerializer,
    ErroSerializer,
    PerfilSerializer,
    SaudeSerializer,
)

ERROS_PADRAO = {401: ErroSerializer, 403: ErroSerializer, 429: ErroSerializer}


class Saude(ApiView):
    """Verificação de disponibilidade. Pública, sem dado algum do sistema."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [AnonRateThrottle]

    @extend_schema(responses={200: SaudeSerializer, 429: ErroSerializer}, auth=[], tags=["infra"])
    def get(self, request):
        return Response({"status": "ok", "versao": "v1"})


def _rotulo(obj):
    return None if obj is None else {"id": obj.pk, "nome": obj.nome}


class Perfil(ApiView):
    """Quem sou eu: conta e vínculos vigentes. Só o necessário (minimização)."""

    escopo_oauth = "perfil"

    @extend_schema(responses={200: PerfilSerializer, **ERROS_PADRAO}, tags=["perfil"])
    def get(self, request):
        u = request.user
        vinculos = policies.vinculos_vigentes(u).select_related("rede", "escola").order_by("pk")
        return Response(
            {
                "id": u.pk,
                "nome": u.nome,
                "email": u.email,
                "vinculos": [
                    {
                        "papel": v.papel,
                        "papel_rotulo": v.get_papel_display(),
                        "rede": _rotulo(v.rede),
                        "escola": _rotulo(v.escola),
                        "inicio": v.inicio,
                        "fim": v.fim,
                    }
                    for v in vinculos
                ],
            }
        )


class MeusAplicativos(ApiView):
    """Aplicativos que a pessoa autorizou a usar a conta."""

    escopo_oauth = "perfil"

    @extend_schema(
        responses={200: AplicativoAutorizadoSerializer(many=True), **ERROS_PADRAO},
        tags=["perfil"],
        summary="Aplicativos com acesso ativo à minha conta",
    )
    def get(self, request):
        dados = AplicativoAutorizadoSerializer(aplicativos_do_usuario(request.user), many=True)
        return Response(dados.data)


class MeuAplicativo(ApiView):
    escopo_oauth = "perfil"

    @extend_schema(
        responses={204: None, **ERROS_PADRAO, 404: ErroSerializer},
        tags=["perfil"],
        summary="Revogar o acesso de um aplicativo (apaga os tokens dele)",
    )
    def delete(self, request, pk):
        revogar_aplicativo(request.user, pk, request=request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)
