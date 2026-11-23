from django.urls import path

from . import views

app_name = "instituicoes"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("<int:pk>/", views.detalhe, name="detalhe"),
    path("<int:pk>/renomear/", views.renomear, name="renomear"),
]
