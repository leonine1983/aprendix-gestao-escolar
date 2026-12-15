from django.urls import path

from . import views, views_comunicados, views_ia, views_planejamento

app_name = "portal"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("painel/", views.painel, name="painel"),
    path("guia/", views.guia_indice, name="guia"),
    path("guia/<int:numero>/", views.guia_licao, name="licao"),
    path("escolas/<int:pk>/indicadores/", views.indicadores, name="indicadores"),
    path("escolas/<int:pk>/ia/", views_ia.ia, name="ia"),
    path(
        "escolas/<int:pk>/comunicados/",
        views_comunicados.comunicados_escola,
        name="comunicados_escola",
    ),
    path("comunicados/<int:pk>/", views_comunicados.comunicado, name="comunicado"),
    path("caixa/comunicados/", views_comunicados.caixa_comunicados, name="caixa_comunicados"),
    path(
        "caixa/comunicados/<int:pk>/confirmar/",
        views_comunicados.confirmar_comunicado,
        name="confirmar_comunicado",
    ),
    path(
        "disciplinas/<int:pk>/planos/",
        views_planejamento.planos_disciplina,
        name="planos_disciplina",
    ),
    path("planos/<int:pk>/", views_planejamento.plano, name="plano"),
    path(
        "escolas/<int:pk>/planejamento/",
        views_planejamento.planejamento_escola,
        name="planejamento_escola",
    ),
    path("plataforma/ia/", views_ia.plataforma_ia, name="plataforma_ia"),
    path("redes/<int:pk>/ia/", views_ia.ia_rede, name="ia_rede"),
    path("turmas/<int:pk>/", views.turma, name="turma"),
    path("disciplinas/<int:pk>/frequencia/", views.frequencia, name="frequencia"),
    path("disciplinas/<int:pk>/notas/", views.notas, name="notas"),
    path("redes/<int:pk>/avaliacao/", views.configuracao_avaliacao, name="configuracao_avaliacao"),
    path("redes/<int:pk>/escalas/", views.escalas, name="escalas"),
    path("turmas/<int:pk>/fechamento/", views.fechamento, name="fechamento"),
    path("disciplinas/<int:pk>/recuperacao/", views.recuperacao, name="recuperacao"),
    path("escolas/<int:pk>/modelos/", views.escola_modelos, name="escola_modelos"),
    path("modelos/<int:pk>/", views.modelo, name="modelo"),
    path("modelos/<int:pk>/simulador/", views.simulador, name="simulador"),
    path("anos/<int:pk>/modelos/", views.modelos, name="modelos"),
    path("anos/<int:pk>/periodos/", views.periodos, name="periodos"),
    path("disciplinas/<int:pk>/avaliacoes/", views.avaliacoes, name="avaliacoes"),
    path("avaliacoes/<int:pk>/notas/", views.notas_avaliacao, name="notas_avaliacao"),
    path("disciplinas/<int:pk>/conceitos/", views.conceitos, name="conceitos"),
    path("matriculas/<int:pk>/parecer/", views.parecer, name="parecer"),
    path("boletim/<int:pk>/", views.boletim, name="boletim"),
    path("aluno/boletim/<int:pk>/", views.boletim_aluno, name="boletim_aluno"),
    path("responsavel/boletim/<int:pk>/", views.boletim_responsavel, name="boletim_responsavel"),
]
