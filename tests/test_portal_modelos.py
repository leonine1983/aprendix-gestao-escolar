"""Tela de modelos de avaliação: só administrador da rede, CSRF, critérios e publicação."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.models import EstadoModelo, ModeloAvaliacao
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pm(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(pm):
    return reverse("portal:modelos", args=[pm.ano.pk])


def criar(client, pm, **extra):
    dados = {
        "acao": "criar",
        "nome": "Padrão",
        "modalidade": "nota_numerica",
        "pontuacao_total": "10",
        "criterios": "Prova - 4\nTrabalho - 3\nParticipação - 3",
    }
    return client.post(url(pm), {**dados, **extra})


def test_acesso(client, pm):
    assert client.get(url(pm)).status_code == 302
    for quem in (pm.u.gestor_a1, pm.sec_a1, pm.u.prof_a1):
        logar(client, quem)
        assert client.get(url(pm)).status_code == 403, quem
        assert criar(client, pm).status_code == 403
    assert not ModeloAvaliacao.objects.exists()
    logar(client, pm.u.gestor_b1)
    assert client.get(url(pm)).status_code == 404
    logar(client, pm.u.admin_a)
    assert client.get(url(pm)).status_code == 200
    assert client.get(reverse("portal:modelos", args=[999999])).status_code == 404


def test_cria_rascunho_publica_e_cria_nova_versao(client, pm):
    logar(client, pm.u.admin_a)
    r = criar(client, pm)
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    m = ModeloAvaliacao.objects.get()
    assert m.estado == EstadoModelo.RASCUNHO and m.criterios.count() == 3
    assert "Padrão" in client.get(r["Location"]).content.decode()
    assert client.post(url(pm), {"acao": "publicar", "modelo": m.pk}).status_code == 302
    m.refresh_from_db()
    assert m.estado == EstadoModelo.PUBLICADO
    assert client.post(url(pm), {"acao": "nova_versao", "modelo": m.pk}).status_code == 302
    assert sorted(ModeloAvaliacao.objects.values_list("versao", flat=True)) == [1, 2]


def test_soma_dos_criterios_deve_fechar_ao_publicar(client, pm):
    logar(client, pm.u.admin_a)
    criar(client, pm, criterios="Prova - 4\nTrabalho - 3")
    m = ModeloAvaliacao.objects.get()
    r = client.post(url(pm), {"acao": "publicar", "modelo": m.pk})
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    m.refresh_from_db()
    assert m.estado == EstadoModelo.RASCUNHO


@pytest.mark.parametrize(
    "extra",
    [
        {"nome": ""},
        {"modalidade": "outra"},
        {"criterios": "Prova 4"},
        {"criterios": "Prova - abc"},
        {"modalidade": "conceito", "criterios": ""},  # sem escala
        {"etapa": "999999"},
    ],
)
def test_entradas_invalidas_nao_criam(client, pm, extra):
    logar(client, pm.u.admin_a)
    r = criar(client, pm, **extra)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not ModeloAvaliacao.objects.exists()


def test_modelo_de_conceito_com_escala_da_rede(client, pm):
    from apps.avaliacao.configuracao import criar_escala

    e = criar_escala(
        pm.u.admin_a,
        pm.rede_a.pk,
        "Conceitos",
        "conceito",
        [{"sigla": "A", "descricao": "Alto"}, {"sigla": "B", "descricao": "Baixo"}],
    )
    logar(client, pm.u.admin_a)
    r = criar(client, pm, modalidade="conceito", escala=e.pk, criterios="")
    assert r.status_code == 302
    assert ModeloAvaliacao.objects.get().escala_id == e.pk


def test_nao_publica_modelo_de_outro_ano(client, pm):
    from apps.avaliacao.configuracao import criar_modelo

    outro = criar_modelo(
        pm.u.admin_a, pm.p_outro_ano.ano_letivo_id, nome="Outro", modalidade="parecer"
    )
    logar(client, pm.u.admin_a)
    assert client.post(url(pm), {"acao": "publicar", "modelo": outro.pk}).status_code == 404
    outro.refresh_from_db()
    assert outro.estado == EstadoModelo.RASCUNHO
    assert client.post(url(pm), {"acao": "publicar", "modelo": "lixo"}).status_code == 404


def test_acao_invalida_csrf_e_metodo(pm):
    cl = Client()
    logar(cl, pm.u.admin_a)
    assert cl.post(url(pm), {"acao": "x"}).status_code == 200
    assert cl.put(url(pm)).status_code == 405
    c = Client(enforce_csrf_checks=True)
    logar(c, pm.u.admin_a)
    assert criar(c, pm).status_code == 403
    assert not ModeloAvaliacao.objects.exists()
