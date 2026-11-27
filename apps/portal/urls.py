from django.urls import path

from . import views

app_name = "portal"

urlpatterns = [
    path("painel/", views.painel, name="painel"),
    path("turmas/<int:pk>/", views.turma, name="turma"),
    path("boletim/<int:pk>/", views.boletim, name="boletim"),
    path("responsavel/boletim/<int:pk>/", views.boletim_responsavel, name="boletim_responsavel"),
]
