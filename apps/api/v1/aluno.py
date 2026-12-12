"""API do aluno: somente a própria matrícula, somente leitura, sem pareceres."""

from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response

from apps.api.base import ApiView
from apps.api.paginacao import Paginacao
from apps.avaliacao.boletim import boletim_do_aluno
from apps.estudantes.policies import estudantes_do_aluno
from apps.frequencia.services import frequencia_do_aluno
from apps.matriculas.models import Matricula, Situacao

from .professor import ERROS
from .responsavel import _intervalo, dados_do_calendario
from .serializers import (
    BoletimSerializer,
    CalendarioSerializer,
    MatriculaDoResponsavelSerializer,
    RegistroDeFrequenciaSerializer,
)


class AlunoView(ApiView):
    escopo_oauth = "aluno"


class MinhasMatriculas(AlunoView):
    @extend_schema(
        responses={200: MatriculaDoResponsavelSerializer(many=True), **ERROS},
        tags=["aluno"],
        summary="Minhas matrículas ativas",
    )
    def get(self, request):
        consulta = (
            Matricula.objects.filter(
                estudante__in=estudantes_do_aluno(request.user), situacao=Situacao.ATIVA
            )
            .select_related("estudante", "turma__escola", "ano_letivo")
            .order_by("-ano_letivo__ano", "pk")
        )
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(consulta, request, view=self)
        return paginador.get_paginated_response(
            MatriculaDoResponsavelSerializer(pagina, many=True).data
        )


class Boletim(AlunoView):
    @extend_schema(
        responses={200: BoletimSerializer, **ERROS},
        tags=["aluno"],
        summary="Meu boletim (notas, faltas, resultado)",
    )
    def get(self, request, pk):
        b = boletim_do_aluno(request.user, pk, request=request._request)
        b["matricula"] = b.pop("matricula_id")
        for d in b["disciplinas"]:
            d["notas"] = [
                {"periodo": ordem, "valor": valor}
                for ordem, valor in sorted(d.pop("notas_por_periodo").items())
            ]
        return Response(BoletimSerializer(b).data)


class Frequencia(AlunoView):
    @extend_schema(
        parameters=[
            OpenApiParameter("de", str, description="Início, AAAA-MM-DD (opcional)."),
            OpenApiParameter("ate", str, description="Fim, AAAA-MM-DD (opcional)."),
        ],
        responses={200: RegistroDeFrequenciaSerializer(many=True), **ERROS},
        tags=["aluno"],
        summary="Minha frequência aula a aula (mais recente primeiro)",
    )
    def get(self, request, pk):
        de, ate = _intervalo(request.query_params, obrigatorio=False)
        _m, consulta = frequencia_do_aluno(
            request.user, pk, de=de, ate=ate, request=request._request
        )
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(consulta, request, view=self)
        return paginador.get_paginated_response(
            RegistroDeFrequenciaSerializer(pagina, many=True).data
        )


class Calendario(AlunoView):
    @extend_schema(
        parameters=[
            OpenApiParameter("de", str, description="Início, AAAA-MM-DD (obrigatório)."),
            OpenApiParameter("ate", str, description="Fim, AAAA-MM-DD (até 400 dias)."),
        ],
        responses={200: CalendarioSerializer, **ERROS},
        tags=["aluno"],
        summary="Calendário da escola da minha matrícula",
    )
    def get(self, request, pk):
        try:
            matricula = Matricula.objects.select_related("turma__escola").get(
                pk=int(pk), estudante__in=estudantes_do_aluno(request.user)
            )
        except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
            raise Http404 from exc
        de, ate = _intervalo(request.query_params, obrigatorio=True)
        return Response(CalendarioSerializer(dados_do_calendario(matricula, de, ate)).data)
