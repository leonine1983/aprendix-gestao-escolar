"""API de comunicados (aluno e responsável) e de planejamento (professor).

Regras e escopo ficam nos serviços (`comunicados`, `planejamento`); aqui só tradução HTTP.
Texto é sempre texto simples."""

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response

from apps.api.base import ApiView
from apps.api.paginacao import Paginacao
from apps.comunicados import services as comunicados
from apps.planejamento import services as planejamento

from .professor import ERROS, ProfessorView
from .serializers import TextoEstrito


class ComunicadoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    titulo = serializers.CharField()
    corpo = serializers.CharField()
    escola = serializers.CharField(source="escola.nome")
    turma = serializers.CharField(source="turma.nome", allow_null=True, default=None)
    versao = serializers.IntegerField()
    atualizado_em = serializers.DateTimeField()
    estado = serializers.ChoiceField(choices=["nova", "atualizada", "lida"])


def _dados_comunicado(itens):
    for c, estado in itens:
        c.estado = estado
        yield c


class _Caixa(ApiView):
    def _lista(self, request):
        itens = comunicados.caixa_de_entrada(request.user)
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(list(_dados_comunicado(itens)), request, view=self)
        return paginador.get_paginated_response(ComunicadoSerializer(pagina, many=True).data)


class _Leitura(ApiView):
    def _confirmar(self, request, pk):
        comunicados.confirmar_leitura(request.user, pk, request=request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ComunicadosDoAluno(_Caixa):
    escopo_oauth = "aluno"

    @extend_schema(
        responses={200: ComunicadoSerializer(many=True), **ERROS},
        tags=["aluno"],
        summary="Meus comunicados (escola e turma, matrículas ativas)",
    )
    def get(self, request):
        return self._lista(request)


class LeituraDoAluno(_Leitura):
    escopo_oauth = "aluno"

    @extend_schema(
        request=None,
        responses={204: None, **ERROS},
        tags=["aluno"],
        summary="Confirmar leitura de um comunicado (idempotente)",
    )
    def post(self, request, pk):
        return self._confirmar(request, pk)


class ComunicadosDoResponsavel(_Caixa):
    escopo_oauth = "responsavel"

    @extend_schema(
        responses={200: ComunicadoSerializer(many=True), **ERROS},
        tags=["responsavel"],
        summary="Comunicados dos estudantes sob minha responsabilidade",
    )
    def get(self, request):
        return self._lista(request)


class LeituraDoResponsavel(_Leitura):
    escopo_oauth = "responsavel"

    @extend_schema(
        request=None,
        responses={204: None, **ERROS},
        tags=["responsavel"],
        summary="Confirmar leitura de um comunicado (idempotente)",
    )
    def post(self, request, pk):
        return self._confirmar(request, pk)


# --- Planejamento (professor) ------------------------------------------------------------------


class PlanoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    disciplina = serializers.IntegerField(source="grade_id", help_text="Id da disciplina da turma.")
    data = serializers.DateField()
    tema = serializers.CharField()
    objetivos = serializers.CharField()
    atividades = serializers.CharField()
    estado = serializers.ChoiceField(choices=["rascunho", "publicado"])
    versao = serializers.IntegerField()
    atualizado_em = serializers.DateTimeField()


class PlanoEntradaSerializer(serializers.Serializer):
    data = serializers.DateField()
    tema = TextoEstrito()
    objetivos = TextoEstrito()
    atividades = TextoEstrito()


class PlanoNovoSerializer(PlanoEntradaSerializer):
    publicar = serializers.BooleanField(default=False)


class PlanosDaDisciplina(ProfessorView):
    @extend_schema(
        responses={200: PlanoSerializer(many=True), **ERROS},
        tags=["professor"],
        summary="Planos de aula da disciplina (titular: os seus, com rascunhos; "
        "coordenação/gestão: só publicados)",
    )
    def get(self, request, pk):
        _grade, consulta = planejamento.da_disciplina(request.user, pk)
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(consulta, request, view=self)
        return paginador.get_paginated_response(PlanoSerializer(pagina, many=True).data)

    @extend_schema(
        request=PlanoNovoSerializer,
        responses={201: PlanoSerializer, **ERROS},
        tags=["professor"],
        summary="Criar plano de aula (só o professor titular da disciplina)",
    )
    def post(self, request, pk):
        planejamento.exigir_titular(request.user, pk)  # autoriza antes de validar o corpo
        entrada = PlanoNovoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        plano = planejamento.criar(
            request.user,
            pk,
            d["data"],
            d["tema"],
            d["objetivos"],
            d["atividades"],
            publicar=d["publicar"],
            request=request._request,
        )
        return Response(PlanoSerializer(plano).data, status=status.HTTP_201_CREATED)


class PlanoDetalhe(ProfessorView):
    @extend_schema(
        responses={200: PlanoSerializer, **ERROS},
        tags=["professor"],
        summary="Ler um plano (rascunho só o autor)",
    )
    def get(self, request, pk):
        return Response(PlanoSerializer(planejamento.ler(request.user, pk)).data)

    @extend_schema(
        request=PlanoEntradaSerializer,
        responses={200: PlanoSerializer, **ERROS},
        tags=["professor"],
        summary="Editar plano (cria nova versão se algo mudou; só o autor titular)",
    )
    def put(self, request, pk):
        planejamento.exigir_autor(request.user, pk)  # autoriza antes de validar o corpo
        entrada = PlanoEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        plano = planejamento.editar(
            request.user,
            pk,
            d["data"],
            d["tema"],
            d["objetivos"],
            d["atividades"],
            request=request._request,
        )
        return Response(PlanoSerializer(plano).data)


class PlanoPublicar(ProfessorView):
    @extend_schema(
        request=None,
        responses={200: PlanoSerializer, **ERROS},
        tags=["professor"],
        summary="Publicar plano (idempotente; só o autor titular)",
    )
    def post(self, request, pk):
        plano = planejamento.publicar(request.user, pk, request=request._request)
        return Response(PlanoSerializer(plano).data)
