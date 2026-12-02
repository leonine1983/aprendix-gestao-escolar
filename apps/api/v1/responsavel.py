"""API do responsável: só estudantes sob sua responsabilidade vigente, só leitura."""

from drf_spectacular.utils import extend_schema
from rest_framework.response import Response

from apps.api.base import ApiView
from apps.api.paginacao import Paginacao
from apps.avaliacao.boletim import boletim_do_responsavel
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.policies import estudantes_do_responsavel

from .professor import ERROS
from .serializers import BoletimSerializer, MatriculaDoResponsavelSerializer


class ResponsavelView(ApiView):
    escopo_oauth = "responsavel"


class MeusEstudantes(ResponsavelView):
    @extend_schema(
        responses={200: MatriculaDoResponsavelSerializer(many=True), **ERROS},
        tags=["responsavel"],
        summary="Matrículas ativas dos estudantes sob minha responsabilidade",
    )
    def get(self, request):
        consulta = (
            Matricula.objects.filter(
                estudante__in=estudantes_do_responsavel(request.user), situacao=Situacao.ATIVA
            )
            .select_related("estudante", "turma__escola", "ano_letivo")
            .order_by("estudante__nome_completo", "pk")
        )
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(consulta, request, view=self)
        dados = MatriculaDoResponsavelSerializer(pagina, many=True).data
        return paginador.get_paginated_response(dados)


class Boletim(ResponsavelView):
    @extend_schema(
        responses={200: BoletimSerializer, **ERROS},
        tags=["responsavel"],
        summary="Boletim da matrícula (notas, faltas, resultado)",
    )
    def get(self, request, pk):
        b = boletim_do_responsavel(request.user, pk, request=request._request)
        b["matricula"] = b.pop("matricula_id")
        for d in b["disciplinas"]:
            d["notas"] = [
                {"periodo": ordem, "valor": valor}
                for ordem, valor in sorted(d.pop("notas_por_periodo").items())
            ]
        return Response(BoletimSerializer(b).data)
