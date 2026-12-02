"""Infraestrutura da API v1: autenticação, MFA, erros, limite de requisições, esquema."""

from datetime import timedelta
from pathlib import Path

import pytest
from django.core.cache import cache
from django.core.exceptions import PermissionDenied as PermissaoNegadaDjango
from django.core.exceptions import ValidationError as ErroValidacaoDjango
from django.core.management import call_command
from django.http import Http404
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.test import APIRequestFactory

from apps.api import erros
from apps.api.paginacao import Paginacao
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from tests.helpers import logar

pytestmark = pytest.mark.django_db

CAMPOS_ERRO = {"codigo", "mensagem", "detalhes"}


@pytest.fixture(autouse=True)
def _limpa_contadores_de_limite():
    cache.clear()
    yield
    cache.clear()


def url(nome):
    return reverse(f"v1:{nome}")


def test_saude_e_publica_e_sem_cache(client):
    r = client.get(url("saude"))
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "versao": "v1"}
    assert r["Cache-Control"] == "no-store"
    assert r["Content-Type"].startswith("application/json")


def test_metodo_nao_permitido_usa_o_formato_de_erro(client):
    r = client.post(url("saude"), {}, content_type="application/json")
    assert r.status_code == 405
    corpo = r.json()
    assert set(corpo) == CAMPOS_ERRO and corpo["codigo"] == "metodo_nao_permitido"


def test_perfil_sem_login_da_401_com_cabecalho_e_formato_padrao(client):
    r = client.get(url("perfil"))
    assert r.status_code == 401
    assert r["WWW-Authenticate"].startswith("Bearer")
    assert set(r.json()) == CAMPOS_ERRO and r.json()["codigo"] == "nao_autenticado"
    assert r["Cache-Control"] == "no-store"


def test_perfil_mostra_so_o_necessario_e_so_vinculos_vigentes(client, cenario):
    c = cenario
    prof = c.u.prof_a1
    prof.nome = "Professora Fictícia"
    prof.save()
    Vinculo.objects.create(
        usuario=prof,
        papel=Papel.COORDENADOR,
        rede=c.rede_a,
        escola=c.a2,
        inicio=timezone.localdate() - timedelta(days=30),
        fim=timezone.localdate() - timedelta(days=1),
    )
    logar(client, prof)
    r = client.get(url("perfil"))
    assert r.status_code == 200
    corpo = r.json()
    assert set(corpo) == {"id", "nome", "email", "vinculos"}  # nada de senha, flags, datas
    assert corpo["email"] == prof.email and corpo["nome"] == "Professora Fictícia"
    assert [(v["papel"], v["escola"]["nome"]) for v in corpo["vinculos"]] == [
        (Papel.PROFESSOR, "Escola A1")
    ]
    assert set(corpo["vinculos"][0]) == {
        "papel", "papel_rotulo", "rede", "escola", "inicio", "fim",
    }  # fmt: skip


def test_perfil_nao_mostra_vinculos_de_outra_pessoa(client, cenario):
    logar(client, cenario.u.sem_vinculo)
    assert client.get(url("perfil")).json()["vinculos"] == []


def test_administrador_rede_tem_escola_nula(client, cenario):
    logar(client, cenario.u.admin_a)
    v = client.get(url("perfil")).json()["vinculos"][0]
    assert v["papel"] == Papel.ADMIN_REDE and v["escola"] is None
    assert v["rede"]["nome"] == "Rede Fictícia A"


def test_mfa_pendente_da_403_com_codigo_proprio(client, cenario):
    logar(client, cenario.u.admin_a, mfa=False)
    r = client.get(url("perfil"))
    assert r.status_code == 403 and r.json()["codigo"] == "mfa_pendente"


def test_usuario_inativo_nao_entra(client, cenario):
    logar(client, cenario.u.prof_a1)
    Usuario.objects.filter(pk=cenario.u.prof_a1.pk).update(is_active=False)
    assert client.get(url("perfil")).status_code == 401


def test_api_nao_tem_interface_navegavel(client, cenario):
    logar(client, cenario.u.prof_a1)
    r = client.get(url("perfil"), HTTP_ACCEPT="text/html")
    assert r["Content-Type"].startswith("application/json") or r.status_code == 406
    assert b"<html" not in r.content.lower()


def test_esquema_exige_login_e_bate_com_o_arquivo_versionado(client, cenario, tmp_path):
    assert client.get(url("esquema")).status_code == 401
    logar(client, cenario.u.prof_a1)
    assert client.get(url("esquema")).status_code == 200
    gerado = tmp_path / "openapi.yaml"
    call_command("spectacular", file=str(gerado), validate=True, fail_on_warn=True)
    versionado = Path(__file__).resolve().parent.parent / "docs" / "api" / "openapi-v1.yaml"
    assert gerado.read_text() == versionado.read_text(), (
        "Contrato mudou: rode `python manage.py spectacular --file docs/api/openapi-v1.yaml` "
        "e revise a diferença (mudança incompatível exige /api/v2/)."
    )


def test_limite_de_requisicoes_anonimas_com_retry_after(client):
    for _ in range(30):
        assert client.get(url("saude")).status_code == 200
    r = client.get(url("saude"))
    assert r.status_code == 429
    assert r.json()["codigo"] == "limite_excedido" and int(r["Retry-After"]) >= 1


def test_limite_nao_e_burlavel_com_x_forwarded_for(client):
    for i in range(30):
        client.get(url("saude"), HTTP_X_FORWARDED_FOR=f"10.0.0.{i}")
    assert client.get(url("saude"), HTTP_X_FORWARDED_FOR="10.9.9.9").status_code == 429


def test_limite_e_por_ip(client):
    for _ in range(31):
        client.get(url("saude"), REMOTE_ADDR="198.51.100.1")
    assert client.get(url("saude"), REMOTE_ADDR="198.51.100.2").status_code == 200


def test_limite_por_usuario_nao_afeta_outro(cenario):
    a, b = Client(), Client()
    logar(a, cenario.u.prof_a1)
    logar(b, cenario.u.sem_vinculo)
    for _ in range(120):
        assert a.get(url("perfil")).status_code == 200
    assert a.get(url("perfil")).status_code == 429
    assert b.get(url("perfil")).status_code == 200


# --- tratamento de erros e paginação (unidades) ---------------------------------------------


def _ctx():
    return {}


def test_erros_do_django_viram_o_formato_padrao():
    r = erros.tratar_excecao(Http404("detalhe interno"), _ctx())
    assert r.status_code == 404 and r.data["codigo"] == "nao_encontrado"
    assert "interno" not in r.data["mensagem"]
    r = erros.tratar_excecao(PermissaoNegadaDjango("segredo"), _ctx())
    assert r.status_code == 403 and r.data == {
        "codigo": "proibido", "mensagem": "Acesso negado.", "detalhes": None,
    }  # fmt: skip
    r = erros.tratar_excecao(ErroValidacaoDjango("Nota inválida."), _ctx())
    assert r.status_code == 400 and r.data["codigo"] == "validacao"
    assert [str(m) for m in r.data["detalhes"]] == ["Nota inválida."]


def test_erro_inesperado_nao_e_tratado_para_nao_vazar_detalhes():
    assert erros.tratar_excecao(RuntimeError("senha=123"), _ctx()) is None


def test_paginacao_padrao_limite_maximo_e_pagina_invalida(cenario):
    for i in range(130):
        Usuario.objects.create_user(email=f"p{i}@exemplo.invalid")

    class Lista(ListAPIView):
        authentication_classes = []
        permission_classes = [AllowAny]
        throttle_classes = []
        pagination_class = Paginacao
        queryset = Usuario.objects.order_by("pk")

        def get_serializer_class(self):
            from rest_framework import serializers

            class S(serializers.Serializer):
                id = serializers.IntegerField()

            return S

    fabrica, visao = APIRequestFactory(), Lista.as_view()
    r = visao(fabrica.get("/x/"))
    assert set(r.data) == {"total", "pagina", "tamanho", "proxima", "anterior", "resultados"}
    assert (
        r.data["tamanho"] == 20 and len(r.data["resultados"]) == 20 and r.data["anterior"] is None
    )
    assert r.data["total"] == Usuario.objects.count() and r.data["proxima"]
    r = visao(fabrica.get("/x/", {"tamanho": 100000}))
    assert r.data["tamanho"] == 100 and len(r.data["resultados"]) == 100
    r = visao(fabrica.get("/x/", {"pagina": 999}))
    assert r.status_code == 404
    r = visao(fabrica.get("/x/", {"pagina": "lixo", "tamanho": "lixo"}))
    assert r.status_code == 404 or r.data["tamanho"] == 20
