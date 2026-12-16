from django.urls import path

from . import views, views_mfa

app_name = "identidade"

urlpatterns = [
    path("conta/ativar/<str:uidb64>/<str:token>/", views.AtivarView.as_view(), name="ativar"),
    path("entrar/", views.EntrarView.as_view(), name="entrar"),
    path("sair/", views.SairView.as_view(), name="sair"),
    path("mfa/", views_mfa.roteador, name="mfa"),
    path("mfa/configurar/", views_mfa.ConfigurarView.as_view(), name="mfa_configurar"),
    path("mfa/verificar/", views_mfa.VerificarView.as_view(), name="mfa_verificar"),
    path("mfa/email/", views_mfa.EmailView.as_view(), name="mfa_email"),
]
