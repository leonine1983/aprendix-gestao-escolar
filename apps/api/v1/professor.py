"""API do professor. Toda regra e autorização vêm dos mesmos serviços do portal."""

from datetime import date, timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.api.base import ApiView
from apps.api.paginacao import Paginacao
from apps.avaliacao.configuracao import modelo_aplicavel
from apps.avaliacao.fechamento import pendencias_em_lote
from apps.avaliacao.lancamento import (
    _obter_avaliacao,
    criar_avaliacao,
    editar_avaliacao,
    excluir_avaliacao,
    exigir_lancamento_direto,
    lancar_notas_avaliacao,
    usa_criterios,
)
from apps.avaliacao.models import (
    Avaliacao,
    ConceitoLancado,
    EstadoFechamento,
    FechamentoPeriodo,
    Modalidade,
    Nota,
    NotaAvaliacao,
    NotaRecuperacao,
    ParecerDescritivo,
    RegistroDesenvolvimento,
)
from apps.avaliacao.registros import (
    _exigir_pode_registrar,
    _matricula,
    lancar_conceito,
    registrar_desenvolvimento,
    registrar_parecer,
    registros_da_matricula,
)
from apps.avaliacao.services import (
    _exigir_pode_lancar_nota,
    calcular_resultados_da_grade,
    decidir_conselho,
    lancar_nota,
    lancar_recuperacao,
)
from apps.estrutura_academica.models import EventoCalendario, PeriodoLetivo, TurmaDisciplina
from apps.frequencia.models import Frequencia
from apps.frequencia.services import exigir_pode_lancar, obter_grade, registrar_frequencia
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula

from .serializers import (
    AvaliacaoEdicaoSerializer,
    AvaliacaoEntradaSerializer,
    AvaliacaoSerializer,
    CalendarioSerializer,
    ConceitosEntradaSerializer,
    ConceitosSerializer,
    ConselhoEntradaSerializer,
    DisciplinaDoProfessorSerializer,
    ErroSerializer,
    EstudanteDaTurmaSerializer,
    FrequenciaEntradaSerializer,
    FrequenciaSerializer,
    ModoDeLancamentoSerializer,
    NotasDeAvaliacaoEntradaSerializer,
    NotasDeAvaliacaoSerializer,
    NotasEntradaSerializer,
    NotasSerializer,
    ParecerDaMatriculaSerializer,
    ParecerEntradaSerializer,
    PendenciaSerializer,
    RecuperacaoEntradaSerializer,
    RecuperacaoSerializer,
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


def _avaliacoes_da(grade, **filtros):
    return (
        Avaliacao.objects.filter(turma_disciplina=grade, **filtros)
        .select_related("criterio")
        .annotate(total_notas=Count("notas"))
        .order_by("criterio__ordem", "id")
    )


def _avaliacao_atual(pk):
    return (
        Avaliacao.objects.filter(pk=pk)
        .select_related("criterio")
        .annotate(total_notas=Count("notas"))
        .get()
    )


class AvaliacoesDaDisciplina(ProfessorView):
    @extend_schema(
        parameters=[OpenApiParameter("periodo", int, description="Id do período (obrigatório).")],
        responses={200: AvaliacaoSerializer(many=True), **ERROS},
        tags=["professor"],
        summary="Avaliações por critério do período",
    )
    def get(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        periodo = _periodo_da_grade(grade, request.query_params.get("periodo"))
        paginador = Paginacao()
        pagina = paginador.paginate_queryset(
            _avaliacoes_da(grade, periodo=periodo), request, view=self
        )
        return paginador.get_paginated_response(AvaliacaoSerializer(pagina, many=True).data)

    @extend_schema(
        request=AvaliacaoEntradaSerializer,
        responses={201: AvaliacaoSerializer, **ERROS},
        tags=["professor"],
        summary="Criar avaliação num critério (soma limitada pelos pontos do critério)",
    )
    def post(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        entrada = AvaliacaoEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        criada = criar_avaliacao(
            request.user,
            grade.pk,
            d["periodo"],
            d["criterio"],
            d["descricao"],
            d["pontuacao_maxima"],
            request=request._request,
        )
        return Response(
            AvaliacaoSerializer(_avaliacao_atual(criada.pk)).data, status=status.HTTP_201_CREATED
        )


class AvaliacaoDetalhe(ProfessorView):
    @extend_schema(
        request=AvaliacaoEdicaoSerializer,
        responses={200: AvaliacaoSerializer, **ERROS},
        tags=["professor"],
        summary="Editar descrição; pontuação só enquanto não há notas",
    )
    def patch(self, request, pk):
        _obter_avaliacao(request.user, pk)  # autoriza (404/403) ANTES de olhar o corpo
        entrada = AvaliacaoEdicaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        av = editar_avaliacao(
            request.user,
            pk,
            descricao=d.get("descricao"),
            pontuacao_maxima=d.get("pontuacao_maxima"),
            request=request._request,
        )
        return Response(AvaliacaoSerializer(_avaliacao_atual(av.pk)).data)

    @extend_schema(
        responses={204: None, **ERROS},
        tags=["professor"],
        summary="Excluir avaliação sem notas",
    )
    def delete(self, request, pk):
        excluir_avaliacao(request.user, pk, request=request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class NotasDaAvaliacao(ProfessorView):
    @extend_schema(
        responses={200: NotasDeAvaliacaoSerializer, **ERROS},
        tags=["professor"],
        summary="Notas lançadas numa avaliação",
    )
    def get(self, request, pk):
        av, _grade = _obter_avaliacao(request.user, pk)
        return Response(NotasDeAvaliacaoSerializer(_dados_das_notas(av)).data)

    @extend_schema(
        request=NotasDeAvaliacaoEntradaSerializer,
        responses={200: NotasDeAvaliacaoSerializer, **ERROS},
        tags=["professor"],
        summary="Lançar, corrigir ou apagar (null) notas da avaliação (tudo ou nada)",
    )
    def put(self, request, pk):
        _obter_avaliacao(request.user, pk)  # autoriza (404/403) ANTES de olhar o corpo
        entrada = NotasDeAvaliacaoEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        av = lancar_notas_avaliacao(
            request.user,
            pk,
            {n["matricula"]: n["valor"] for n in entrada.validated_data["notas"]},
            request=request._request,
        )
        return Response(NotasDeAvaliacaoSerializer(_dados_das_notas(av)).data)


def _dados_das_notas(av):
    notas = NotaAvaliacao.objects.filter(avaliacao=av).order_by("matricula_id")
    return {
        "avaliacao": av.pk,
        "pontuacao_maxima": av.pontuacao_maxima,
        "notas": [{"matricula": n.matricula_id, "valor": n.valor} for n in notas],
    }


PENDENTES_DE_CONSELHO = ("abaixo_da_media", "reprovado_recuperacao", "reprovado_faltas")


def _linhas_de_recuperacao(usuario, grade):
    papeis = policies.papeis_na_escola(usuario, grade.turma.escola)
    gestao = bool(papeis & policies.PAPEIS_GESTAO) or usuario.is_superuser
    atuais = {
        r.matricula_id: r.valor for r in NotaRecuperacao.objects.filter(turma_disciplina=grade)
    }
    matriculas = list(
        Matricula.objects.filter(turma=grade.turma, situacao="ativa")
        .select_related("estudante")
        .order_by("estudante__nome_completo", "id")
    )
    calculos = calcular_resultados_da_grade(grade, matriculas)
    linhas = []
    for m in matriculas:
        calculo = calculos[m.pk]
        resultado = str(calculo["resultado"])
        linhas.append(
            {
                "matricula": m.pk,
                "estudante": m.estudante.nome_completo,
                "media_final": calculo["media_final"],
                "resultado": resultado,
                "recuperacao": atuais.get(m.pk),
                "pode_decidir_conselho": gestao and resultado in PENDENTES_DE_CONSELHO,
            }
        )
    return {"resultados": linhas}


class RecuperacaoDaDisciplina(ProfessorView):
    @extend_schema(
        responses={200: RecuperacaoSerializer, **ERROS},
        tags=["professor"],
        summary="Média, resultado e nota de recuperação de cada estudante",
    )
    def get(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        return Response(RecuperacaoSerializer(_linhas_de_recuperacao(request.user, grade)).data)

    @extend_schema(
        request=RecuperacaoEntradaSerializer,
        responses={200: RecuperacaoSerializer, **ERROS},
        tags=["professor"],
        summary="Lançar ou corrigir recuperação (tudo ou nada; não há exclusão)",
    )
    def put(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        entrada = RecuperacaoEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        with transaction.atomic():  # uma nota recusada desfaz o lote inteiro
            for n in entrada.validated_data["notas"]:
                lancar_recuperacao(
                    request.user,
                    grade.pk,
                    n["matricula"],
                    n["valor"],
                    request=request._request,
                )
        return Response(RecuperacaoSerializer(_linhas_de_recuperacao(request.user, grade)).data)


class ConselhoDaDisciplina(ProfessorView):
    @extend_schema(
        request=ConselhoEntradaSerializer,
        responses={200: RecuperacaoSerializer, **ERROS},
        tags=["professor"],
        summary="Aprovar pelo conselho (só gestão; justificativa de 10 a 500 caracteres)",
    )
    def post(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        entrada = ConselhoEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        decidir_conselho(
            request.user, grade.pk, d["matricula"], d["justificativa"], request=request._request
        )
        return Response(RecuperacaoSerializer(_linhas_de_recuperacao(request.user, grade)).data)


def _periodo_da_turma(turma, bruto):
    try:
        return PeriodoLetivo.objects.get(pk=int(bruto), ano_letivo_id=turma.ano_letivo_id)
    except (PeriodoLetivo.DoesNotExist, ValueError, TypeError):
        raise ValidationError({"periodo": ["Período inválido para esta turma."]}) from None


def _dados_do_parecer(matricula, periodo):
    geral = ParecerDescritivo.objects.filter(
        matricula=matricula, periodo=periodo, turma_disciplina=None
    ).first()
    campos = RegistroDesenvolvimento.objects.filter(matricula=matricula, periodo=periodo).order_by(
        "campo"
    )
    return {
        "matricula": matricula.pk,
        "periodo": periodo.pk,
        "parecer": geral.texto if geral else None,
        "desenvolvimento": [{"campo": r.campo, "texto": r.texto} for r in campos],
    }


class ParecerDaMatricula(ProfessorView):
    @extend_schema(
        parameters=[OpenApiParameter("periodo", int, description="Id do período (obrigatório).")],
        responses={200: ParecerDaMatriculaSerializer, **ERROS},
        tags=["professor"],
        summary="Parecer geral e desenvolvimento por campo de experiência",
    )
    def get(self, request, pk):
        matricula = _matricula(request.user, pk)
        registros_da_matricula(request.user, matricula.pk)  # 404 sem relação com a turma
        periodo = _periodo_da_turma(matricula.turma, request.query_params.get("periodo"))
        return Response(ParecerDaMatriculaSerializer(_dados_do_parecer(matricula, periodo)).data)

    @extend_schema(
        request=ParecerEntradaSerializer,
        responses={200: ParecerDaMatriculaSerializer, **ERROS},
        tags=["professor"],
        summary="Registrar parecer e/ou desenvolvimento (tudo ou nada; campo omitido não muda)",
    )
    def put(self, request, pk):
        matricula = _matricula(request.user, pk)  # 404 fora do escopo
        _exigir_pode_registrar(request.user, matricula.turma)  # 403 sem papel
        entrada = ParecerEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        periodo = _periodo_da_turma(matricula.turma, d["periodo"])
        with transaction.atomic():  # um registro recusado desfaz o lote inteiro
            if "parecer" in d:
                registrar_parecer(
                    request.user, matricula.pk, periodo.pk, d["parecer"], request=request._request
                )
            for campo, texto in d.get("desenvolvimento", {}).items():
                registrar_desenvolvimento(
                    request.user, matricula.pk, periodo.pk, campo, texto, request=request._request
                )
        return Response(ParecerDaMatriculaSerializer(_dados_do_parecer(matricula, periodo)).data)


def _modelo_de_conceitos(grade):
    modelo = modelo_aplicavel(grade)
    if modelo is None or modelo.modalidade not in (Modalidade.CONCEITO, Modalidade.HABILIDADES):
        raise ValidationError("Esta disciplina não usa conceitos nem habilidades.")
    return modelo


def _descritor(modelo, bruto):
    if modelo.modalidade != Modalidade.HABILIDADES:
        return ""
    return " ".join(str(bruto or "").split())


def _dados_dos_conceitos(grade, modelo, periodo, descritor):
    atuais = ConceitoLancado.objects.filter(
        turma_disciplina=grade, periodo=periodo, descritor=descritor
    ).order_by("matricula_id")
    return {
        "modalidade": modelo.modalidade,
        "periodo": periodo.pk,
        "descritor": descritor,
        "niveis": list(modelo.escala.niveis.order_by("ordem")),
        "conceitos": [{"matricula": c.matricula_id, "nivel": c.nivel_id} for c in atuais],
    }


class ConceitosDaDisciplina(ProfessorView):
    @extend_schema(
        parameters=[
            OpenApiParameter("periodo", int, description="Id do período (obrigatório)."),
            OpenApiParameter(
                "descritor", str, description="Habilidade (só modelo de habilidades)."
            ),
        ],
        responses={200: ConceitosSerializer, **ERROS},
        tags=["professor"],
        summary="Conceitos ou níveis de habilidade lançados no período",
    )
    def get(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        modelo = _modelo_de_conceitos(grade)
        periodo = _periodo_da_grade(grade, request.query_params.get("periodo"))
        descritor = _descritor(modelo, request.query_params.get("descritor"))
        return Response(
            ConceitosSerializer(_dados_dos_conceitos(grade, modelo, periodo, descritor)).data
        )

    @extend_schema(
        request=ConceitosEntradaSerializer,
        responses={200: ConceitosSerializer, **ERROS},
        tags=["professor"],
        summary="Lançar ou corrigir conceitos/habilidades (tudo ou nada; sem exclusão)",
    )
    def put(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        entrada = ConceitosEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        modelo = _modelo_de_conceitos(grade)
        periodo = _periodo_da_grade(grade, d["periodo"])
        descritor = _descritor(modelo, d["descritor"])
        if modelo.modalidade == Modalidade.CONCEITO and d["descritor"].strip():
            raise ValidationError({"descritor": ["Modelo de conceito não usa habilidade."]})
        with transaction.atomic():  # um conceito recusado desfaz o lote inteiro
            for c in d["conceitos"]:
                lancar_conceito(
                    request.user,
                    grade.pk,
                    c["matricula"],
                    periodo.pk,
                    c["nivel"],
                    descritor=descritor,
                    request=request._request,
                )
        return Response(
            ConceitosSerializer(_dados_dos_conceitos(grade, modelo, periodo, descritor)).data
        )


MAX_DIAS_CALENDARIO = 400


def _data(bruto, nome):
    try:
        return date.fromisoformat(str(bruto))
    except ValueError:
        raise ValidationError({nome: ["Use a data no formato AAAA-MM-DD."]}) from None


class CalendarioDaDisciplina(ProfessorView):
    @extend_schema(
        parameters=[
            OpenApiParameter("de", str, description="Início, AAAA-MM-DD (obrigatório)."),
            OpenApiParameter(
                "ate", str, description="Fim, AAAA-MM-DD (obrigatório; até 400 dias)."
            ),
        ],
        responses={200: CalendarioSerializer, **ERROS},
        tags=["professor"],
        summary="Períodos do ano letivo e exceções do calendário da escola",
    )
    def get(self, request, pk):
        grade = _grade_de_notas(request.user, pk)
        de = _data(request.query_params.get("de"), "de")
        ate = _data(request.query_params.get("ate"), "ate")
        if ate < de or (ate - de) > timedelta(days=MAX_DIAS_CALENDARIO):
            raise ValidationError({"ate": ["Intervalo inválido (máximo de 400 dias)."]})
        escola = grade.turma.escola
        eventos = (
            EventoCalendario.objects.filter(rede_id=escola.rede_id, data__range=(de, ate))
            .filter(Q(escola__isnull=True) | Q(escola=escola))
            .order_by("data", "tipo", "id")
        )
        periodos = PeriodoLetivo.objects.filter(ano_letivo_id=grade.turma.ano_letivo_id).order_by(
            "ordem"
        )
        dados = {
            "de": de,
            "ate": ate,
            "periodos": periodos,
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
        return Response(CalendarioSerializer(dados).data)


class MinhasPendencias(ProfessorView):
    @extend_schema(
        responses={200: PendenciaSerializer(many=True), **ERROS},
        tags=["professor"],
        summary="Notas do período ainda sem lançamento nas minhas disciplinas",
    )
    def get(self, request):
        usuario = request.user
        hoje = timezone.localdate()
        escolas = (
            policies.vinculos_vigentes(usuario)
            .filter(papel=Papel.PROFESSOR, escola__isnull=False)
            .values("escola_id")
        )
        grades = list(
            TurmaDisciplina.objects.filter(professor=usuario, turma__escola_id__in=escolas)
            .select_related("disciplina", "turma__escola")
            .order_by("turma__nome", "disciplina__nome", "pk")
        )
        anos = {g.turma.ano_letivo_id for g in grades}
        periodos = list(
            PeriodoLetivo.objects.filter(ano_letivo_id__in=anos, inicio__lte=hoje).order_by(
                "ano_letivo_id", "ordem"
            )
        )
        fechados = set(
            FechamentoPeriodo.objects.filter(
                turma_id__in={g.turma_id for g in grades}, estado=EstadoFechamento.FECHADO
            ).values_list("turma_id", "periodo_id")
        )
        abertos = {}  # (turma, período) ainda não fechados, em ordem estável
        for g in grades:
            for p in periodos:
                if p.ano_letivo_id == g.turma.ano_letivo_id and (g.turma_id, p.pk) not in fechados:
                    abertos.setdefault((g.turma_id, p.pk), (g.turma, p))
        cache = pendencias_em_lote(abertos.values())
        resultado = []
        for g in grades:
            for p in periodos:
                chave = (g.turma_id, p.pk)
                if chave not in cache:
                    continue
                total = sum(1 for _m, grade_id in cache[chave] if grade_id == g.pk)
                if total:
                    resultado.append(
                        {
                            "disciplina": g.pk,
                            "disciplina_nome": g.disciplina.nome,
                            "turma_nome": g.turma.nome,
                            "periodo": p.pk,
                            "periodo_nome": p.nome,
                            "prazo_lancamento": p.prazo_lancamento,
                            "notas_pendentes": total,
                        }
                    )
        return Response(PendenciaSerializer(resultado, many=True).data)
