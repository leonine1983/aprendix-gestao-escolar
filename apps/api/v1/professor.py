"""API do professor. Toda regra e autorização vêm dos mesmos serviços do portal."""

from datetime import date

from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.api.base import ApiView
from apps.api.paginacao import Paginacao
from apps.avaliacao.lancamento import exigir_lancamento_direto, usa_criterios
from apps.avaliacao.models import EstadoFechamento, FechamentoPeriodo, Nota
from apps.avaliacao.services import _exigir_pode_lancar_nota, lancar_nota
from apps.estrutura_academica.models import PeriodoLetivo, TurmaDisciplina
from apps.frequencia.models import Frequencia
from apps.frequencia.services import exigir_pode_lancar, obter_grade, registrar_frequencia
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula

from .serializers import (
    DisciplinaDoProfessorSerializer,
    ErroSerializer,
    EstudanteDaTurmaSerializer,
    FrequenciaEntradaSerializer,
    FrequenciaSerializer,
    ModoDeLancamentoSerializer,
    NotasEntradaSerializer,
    NotasSerializer,
)

ERROS = {400: ErroSerializer, 401: ErroSerializer, 403: ErroSerializer, 404: ErroSerializer}


class ProfessorView(ApiView):
    escopo_oauth = "professor"


def _grade_lancavel(usuario, pk):
    """404 fora do escopo, 403 sem direito de lançar (igual ao portal)."""
    grade = obter_grade(usuario, pk)
    exigir_pode_lancar(usuario, grade)
    return grade


class MinhasDisciplinas(ProfessorView):
    @extend_schema(
        responses={200: DisciplinaDoProfessorSerializer(many=True), **ERROS},
        tags=["professor"],
        summary="Disciplinas em que sou o professor atribuído",
    )
    def get(self, request):
        usuario = request.user
        escolas = (
            policies.vinculos_vigentes(usuario)
            .filter(papel=Papel.PROFESSOR, escola__isnull=False)
            .values("escola_id")
        )
        consulta = (
            TurmaDisciplina.objects.filter(professor=usuario, turma__escola_id__in=escolas)
            .select_related("disciplina", "turma__escola", "turma__ano_letivo")
            .order_by("turma__escola__nome", "turma__nome", "disciplina__nome", "pk")
        )
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(consulta, request, view=self)
        dados = DisciplinaDoProfessorSerializer(pagina, many=True).data
        return paginador.get_paginated_response(dados)


class EstudantesDaDisciplina(ProfessorView):
    @extend_schema(
        responses={200: EstudanteDaTurmaSerializer(many=True), **ERROS},
        tags=["professor"],
        summary="Estudantes com matrícula ativa na turma da disciplina",
    )
    def get(self, request, pk):
        grade = _grade_lancavel(request.user, pk)
        consulta = (
            Matricula.objects.filter(turma_id=grade.turma_id, situacao="ativa")
            .select_related("estudante")
            .order_by("estudante__nome_completo", "pk")
        )
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(consulta, request, view=self)
        return paginador.get_paginated_response(EstudanteDaTurmaSerializer(pagina, many=True).data)


class FrequenciaDaAula(ProfessorView):
    @extend_schema(
        parameters=[
            OpenApiParameter("data", str, description="AAAA-MM-DD (obrigatório)."),
            OpenApiParameter("numero", int, description="Número da aula no dia (padrão 1)."),
        ],
        responses={200: FrequenciaSerializer, **ERROS},
        tags=["professor"],
        summary="Frequência já lançada numa aula",
    )
    def get(self, request, pk):
        grade = _grade_lancavel(request.user, pk)
        try:
            data = date.fromisoformat(request.query_params.get("data", ""))
            numero = int(request.query_params.get("numero", 1))
        except ValueError as exc:
            raise ValidationError(
                {"data": ["Informe data (AAAA-MM-DD) e numero válidos."]}
            ) from exc
        marcacoes = [
            {"matricula": m, "situacao": s}
            for m, s in Frequencia.objects.filter(
                aula__turma_disciplina=grade, aula__data=data, aula__numero=numero
            )
            .order_by("matricula_id")
            .values_list("matricula_id", "situacao")
        ]
        return Response({"data": data, "numero": numero, "marcacoes": marcacoes})

    @extend_schema(
        request=FrequenciaEntradaSerializer,
        responses={200: FrequenciaSerializer, **ERROS},
        tags=["professor"],
        summary="Lançar ou corrigir a frequência de uma aula (tudo ou nada)",
    )
    def put(self, request, pk):
        grade = _grade_lancavel(request.user, pk)
        entrada = FrequenciaEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        registrar_frequencia(
            request.user,
            grade.pk,
            d["data"],
            {m["matricula"]: m["situacao"] for m in d["marcacoes"]},
            numero=d["numero"],
            request=request._request,
        )
        return Response(
            {"data": d["data"], "numero": d["numero"], "marcacoes": d["marcacoes"]},
            status=status.HTTP_200_OK,
        )


def _grade_de_notas(usuario, pk):
    """Mesma regra do portal para notas: professor atribuído, administração ou coordenador."""
    grade = obter_grade(usuario, pk)
    _exigir_pode_lancar_nota(usuario, grade)
    return grade


def _periodo_da_grade(grade, bruto):
    try:
        return PeriodoLetivo.objects.get(pk=int(bruto), ano_letivo_id=grade.turma.ano_letivo_id)
    except (PeriodoLetivo.DoesNotExist, ValueError, TypeError):
        raise ValidationError({"periodo": ["Período inválido para esta turma."]}) from None


class ModoDeLancamento(ProfessorView):
    @extend_schema(
        responses={200: ModoDeLancamentoSerializer, **ERROS},
        tags=["professor"],
        summary="Como lançar nota nesta disciplina e quais períodos existem",
    )
    def get(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        fechados = set(
            FechamentoPeriodo.objects.filter(
                turma=grade.turma, estado=EstadoFechamento.FECHADO
            ).values_list("periodo_id", flat=True)
        )
        periodos = PeriodoLetivo.objects.filter(ano_letivo_id=grade.turma.ano_letivo_id).order_by(
            "ordem"
        )
        modelo = usa_criterios(grade)
        dados = {
            "lancamento": "direto" if modelo is None else "criterios",
            "periodos": [
                {"id": p.pk, "ordem": p.ordem, "nome": p.nome, "fechado": p.pk in fechados}
                for p in periodos
            ],
            "criterios": []
            if modelo is None
            else [
                {"id": c.pk, "nome": c.nome, "pontuacao_maxima": c.pontuacao_maxima}
                for c in modelo.criterios.all()
            ],
        }
        return Response(ModoDeLancamentoSerializer(dados).data)


class NotasDiretas(ProfessorView):
    @extend_schema(
        parameters=[OpenApiParameter("periodo", int, description="Id do período (obrigatório).")],
        responses={200: NotasSerializer, **ERROS},
        tags=["professor"],
        summary="Notas do período lançadas diretamente",
    )
    def get(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        exigir_lancamento_direto(grade)
        periodo = _periodo_da_grade(grade, request.query_params.get("periodo"))
        notas = Nota.objects.filter(turma_disciplina=grade, periodo=periodo).order_by(
            "matricula_id"
        )
        dados = {
            "periodo": periodo.pk,
            "notas": [{"matricula": n.matricula_id, "valor": n.valor} for n in notas],
        }
        return Response(NotasSerializer(dados).data)

    @extend_schema(
        request=NotasEntradaSerializer,
        responses={200: NotasSerializer, **ERROS},
        tags=["professor"],
        summary="Lançar ou corrigir notas do período (tudo ou nada)",
    )
    def put(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        entrada = NotasEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        periodo = _periodo_da_grade(grade, d["periodo"])
        with transaction.atomic():  # uma nota recusada desfaz o lote inteiro
            for n in d["notas"]:
                lancar_nota(
                    request.user,
                    grade.pk,
                    n["matricula"],
                    periodo.pk,
                    n["valor"],
                    request=request._request,
                )
        return Response(NotasSerializer({"periodo": periodo.pk, "notas": d["notas"]}).data)
