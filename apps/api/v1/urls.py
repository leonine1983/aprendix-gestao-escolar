from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from apps.api.permissions import AutenticadoComMfa

from . import aluno, comunicacao, professor, responsavel, views

app_name = "v1"

urlpatterns = [
    path("saude/", views.Saude.as_view(), name="saude"),
    path("perfil/", views.Perfil.as_view(), name="perfil"),
    path("professor/disciplinas/", professor.MinhasDisciplinas.as_view(), name="prof_disciplinas"),
    path(
        "professor/disciplinas/<int:pk>/estudantes/",
        professor.EstudantesDaDisciplina.as_view(),
        name="prof_estudantes",
    ),
    path(
        "professor/disciplinas/<int:pk>/frequencia/",
        professor.FrequenciaDaAula.as_view(),
        name="prof_frequencia",
    ),
    path("responsavel/estudantes/", responsavel.MeusEstudantes.as_view(), name="resp_estudantes"),
    path(
        "responsavel/matriculas/<int:pk>/boletim/",
        responsavel.Boletim.as_view(),
        name="resp_boletim",
    ),
    path(
        "professor/disciplinas/<int:pk>/lancamento/",
        professor.ModoDeLancamento.as_view(),
        name="prof_lancamento",
    ),
    path(
        "professor/disciplinas/<int:pk>/notas/",
        professor.NotasDiretas.as_view(),
        name="prof_notas",
    ),
    path(
        "professor/disciplinas/<int:pk>/avaliacoes/",
        professor.AvaliacoesDaDisciplina.as_view(),
        name="prof_avaliacoes",
    ),
    path(
        "professor/avaliacoes/<int:pk>/",
        professor.AvaliacaoDetalhe.as_view(),
        name="prof_avaliacao",
    ),
    path(
        "professor/avaliacoes/<int:pk>/notas/",
        professor.NotasDaAvaliacao.as_view(),
        name="prof_avaliacao_notas",
    ),
    path(
        "professor/disciplinas/<int:pk>/recuperacao/",
        professor.RecuperacaoDaDisciplina.as_view(),
        name="prof_recuperacao",
    ),
    path(
        "professor/disciplinas/<int:pk>/conselho/",
        professor.ConselhoDaDisciplina.as_view(),
        name="prof_conselho",
    ),
    path(
        "professor/matriculas/<int:pk>/parecer/",
        professor.ParecerDaMatricula.as_view(),
        name="prof_parecer",
    ),
    path(
        "professor/disciplinas/<int:pk>/conceitos/",
        professor.ConceitosDaDisciplina.as_view(),
        name="prof_conceitos",
    ),
    path(
        "professor/disciplinas/<int:pk>/calendario/",
        professor.CalendarioDaDisciplina.as_view(),
        name="prof_calendario",
    ),
    path("professor/pendencias/", professor.MinhasPendencias.as_view(), name="prof_pendencias"),
    path(
        "responsavel/matriculas/<int:pk>/frequencia/",
        responsavel.Frequencia.as_view(),
        name="resp_frequencia",
    ),
    path(
        "responsavel/matriculas/<int:pk>/calendario/",
        responsavel.Calendario.as_view(),
        name="resp_calendario",
    ),
    path("aluno/matriculas/", aluno.MinhasMatriculas.as_view(), name="aluno_matriculas"),
    path("aluno/matriculas/<int:pk>/boletim/", aluno.Boletim.as_view(), name="aluno_boletim"),
    path(
        "aluno/matriculas/<int:pk>/frequencia/",
        aluno.Frequencia.as_view(),
        name="aluno_frequencia",
    ),
    path(
        "aluno/matriculas/<int:pk>/calendario/",
        aluno.Calendario.as_view(),
        name="aluno_calendario",
    ),
    path("perfil/aplicativos/", views.MeusAplicativos.as_view(), name="aplicativos"),
    path("perfil/aplicativos/<int:pk>/", views.MeuAplicativo.as_view(), name="aplicativo"),
    path(
        "esquema/",
        SpectacularAPIView.as_view(permission_classes=[AutenticadoComMfa]),
        name="esquema",
    ),
    path("aluno/comunicados/", comunicacao.ComunicadosDoAluno.as_view(), name="aluno_comunicados"),
    path(
        "aluno/comunicados/<int:pk>/leitura/",
        comunicacao.LeituraDoAluno.as_view(),
        name="aluno_comunicado_leitura",
    ),
    path(
        "responsavel/comunicados/",
        comunicacao.ComunicadosDoResponsavel.as_view(),
        name="resp_comunicados",
    ),
    path(
        "responsavel/comunicados/<int:pk>/leitura/",
        comunicacao.LeituraDoResponsavel.as_view(),
        name="resp_comunicado_leitura",
    ),
    path(
        "professor/disciplinas/<int:pk>/planos/",
        comunicacao.PlanosDaDisciplina.as_view(),
        name="prof_planos",
    ),
    path("professor/planos/<int:pk>/", comunicacao.PlanoDetalhe.as_view(), name="prof_plano"),
    path(
        "professor/planos/<int:pk>/publicar/",
        comunicacao.PlanoPublicar.as_view(),
        name="prof_plano_publicar",
    ),
]
