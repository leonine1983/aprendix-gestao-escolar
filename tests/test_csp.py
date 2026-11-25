import pytest
from django.urls import reverse

from tests.helpers import logar

pytestmark = pytest.mark.django_db


def _csp(resposta):
    return resposta["Content-Security-Policy"]


@pytest.mark.parametrize("nome", ["identidade:entrar"])
def test_paginas_publicas_tem_csp_restritiva(client, nome):
    politica = _csp(client.get(reverse(nome)))
    assert "default-src 'none'" in politica
    assert "frame-ancestors 'none'" in politica
    assert "script-src 'self'" in politica
    assert "unsafe-inline" not in politica
    assert "unsafe-eval" not in politica


def test_api_json_tambem_recebe_csp(client, cenario):
    logar(client, cenario.u.prof_a1)
    assert "default-src 'none'" in _csp(client.get(reverse("instituicoes:lista")))


def test_paginas_de_mfa_nao_usam_script_nem_estilo_inline(client, cenario):
    logar(client, cenario.u.gestor_a1, mfa=False)
    corpo = client.get(reverse("identidade:mfa_configurar")).content.decode().lower()
    assert "<script" not in corpo
    assert " style=" not in corpo
    assert "<style" not in corpo
    assert " onclick=" not in corpo


def test_admin_funciona_sob_a_csp(client, cenario):
    logar(client, cenario.u.superuser)
    resposta = client.get(reverse("admin:index"))
    assert resposta.status_code == 200
    corpo = resposta.content.decode().lower()
    assert "<script>" not in corpo.replace("<script src", "")
