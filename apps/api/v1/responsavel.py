"""API do responsável: só estudantes sob sua responsabilidade vigente, só leitura."""

from datetime import timedelta

from django.db.models import Q
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.api.base import ApiView
from apps.api.paginacao import Paginacao
from apps.avaliacao.boletim import boletim_do_responsavel
from apps.estrutura_academica.models import EventoCalendario, PeriodoLetivo
from apps.frequencia.services import frequencia_do_responsavel
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.policies import estudantes_do_responsavel

from .professor import ERROS, MAX_DIAS_CALENDARIO, _data
from .serializers import (
    BoletimSerializer,
    CalendarioSerializer,
    MatriculaDoResponsavelSerializer,
    RegistroDeFrequenciaSerializer,
)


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


def _intervalo(params, obrigatorio):
    bruto_de, bruto_ate = params.get("de"), params.get("ate")
    if obrigatorio or bruto_de is not None:
        de = _data(bruto_de, "de")
    else:
        de = None
    if obrigatorio or bruto_ate is not None:
        ate = _data(bruto_ate, "ate")
    else:
        ate = None
    if de and ate and (ate < de or (ate - de) > timedelta(days=MAX_DIAS_CALENDARIO)):
        raise ValidationError({"ate": ["Intervalo inválido (máximo de 400 dias)."]})
    return de, ate


class Frequencia(ResponsavelView):
    @extend_schema(
        parameters=[
            OpenApiParameter("de", str, description="Início, AAAA-MM-DD (opcional)."),
            OpenApiParameter("ate", str, description="Fim, AAAA-MM-DD (opcional)."),
        ],
        responses={200: RegistroDeFrequenciaSerializer(many=True), **ERROS},
        tags=["responsavel"],
        summary="Frequência aula a aula da matrícula (mais recente primeiro)",
    )
    def get(self, request, pk):
        de, ate = _intervalo(request.query_params, obrigatorio=False)
        _matricula, consulta = frequencia_do_responsavel(
            request.user, pk, de=de, ate=ate, request=request._request
        )
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(consulta, request, view=self)
        return paginador.get_paginated_response(
            RegistroDeFrequenciaSerializer(pagina, many=True).data
        )


def dados_do_calendario(matricula, de, ate):
    """Períodos e exceções do calendário da escola da matrícula (compartilhado com o aluno)."""
    escola = matricula.turma.escola
    eventos = (
        EventoCalendario.objects.filter(rede_id=escola.rede_id, data__range=(de, ate))
        .filter(Q(escola__isnull=True) | Q(escola=escola))
        .order_by("data", "tipo", "id")
    )
    periodos = PeriodoLetivo.objects.filter(ano_letivo_id=matricula.turma.ano_letivo_id)
    return {
        "de": de,
        "ate": ate,
        "periodos": periodos.order_by("ordem"),
        "eventos": [
            {
                "data": e.data,
                "tipo": e.tipo,
                "descricao": e.descricao,
                "escopo": "escola" if e.escola_id else "rede",
            }
            for e in eventos
        ],
    }


class Calendario(ResponsavelView):
    @extend_schema(
        parameters=[
            OpenApiParameter("de", str, description="Início, AAAA-MM-DD (obrigatório)."),
            OpenApiParameter("ate", str, description="Fim, AAAA-MM-DD (até 400 dias)."),
        ],
        responses={200: CalendarioSerializer, **ERROS},
        tags=["responsavel"],
        summary="Períodos e exceções do calendário da escola da matrícula",
    )
    def get(self, request, pk):
        try:
            matricula = Matricula.objects.select_related("turma__escola").get(
                pk=int(pk), estudante__in=estudantes_do_responsavel(request.user)
            )
        except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
            raise Http404 from exc
        de, ate = _intervalo(request.query_params, obrigatorio=True)
        return Response(CalendarioSerializer(dados_do_calendario(matricula, de, ate)).data)
