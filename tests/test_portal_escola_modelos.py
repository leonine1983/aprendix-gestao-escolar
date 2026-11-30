"""Personalização pela escola: gestor só com a chave da rede, só modelos da própria escola."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.configuracao import atualizar_configuracao, criar_modelo
from apps.avaliacao.models import EstadoModelo, ModeloAvaliacao
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

CRITERIOS = [{"nome": "Prova", "pontuacao_maxima": "10"}]


@pytest.fixture
def pe(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.escola = x.g_mat.turma.escola
    x.outra = type(x.escola).objects.filter(rede=x.escola.rede).exclude(pk=x.escola.pk).first()
    return x


def ligar(pe, valor=True):
    atualizar_configuracao(pe.u.admin_a, pe.ano.rede_id, escola_pode_personalizar=valor)


def url(pe, escola=None):
    return reverse("portal:escola_modelos", args=[(escola or pe.escola).pk])


def criar(client, pe, **extra):
    dados = {
        "acao": "criar",
        "ano": pe.ano.pk,
        "nome": "Da escola",
        "modalidade": "nota_numerica",
        "pontuacao_total": "10",
        "criterios": "Prova - 10",
    }
    return client.post(url(pe), {**dados, **extra})


def test_acesso(client, pe):
    assert client.get(url(pe)).status_code == 302
    logar(client, pe.u.gestor_a1)
    assert client.get(url(pe)).status_code == 403  # chave desligada
    assert criar(client, pe).status_code == 403
    assert not ModeloAvaliacao.objects.exists()
    ligar(pe)
    assert client.get(url(pe)).status_code == 200
    for quem in (pe.u.prof_a1, pe.sec_a1):
        logar(client, quem)
        assert client.get(url(pe)).status_code == 403, quem
    for quem in (pe.u.gestor_b1, pe.gestor_a2):
        logar(client, quem)
        assert client.get(url(pe)).status_code == 404, quem
    for quem in (pe.u.admin_a, pe.u.superuser):
        logar(client, quem)
        assert client.get(url(pe)).status_code == 200
    assert client.get(reverse("portal:escola_modelos", args=[999999])).status_code == 404


def test_gestor_cria_publica_e_versiona_modelo_da_escola(client, pe):
    ligar(pe)
    logar(client, pe.u.gestor_a1)
    r = criar(client, pe, escola=pe.outra.pk)  # tentativa de escolher outra escola: ignorada
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    m = ModeloAvaliacao.objects.get()
    assert m.escola_id == pe.escola.pk and m.estado == EstadoModelo.RASCUNHO
    assert "Da escola" in client.get(r["Location"]).content.decode()
    assert (
        client.post(url(pe), {"acao": "publicar", "ano": pe.ano.pk, "modelo": m.pk}).status_code
        == 302
    )
    m.refresh_from_db()
    assert m.estado == EstadoModelo.PUBLICADO
    client.post(url(pe), {"acao": "nova_versao", "ano": pe.ano.pk, "modelo": m.pk})
    assert ModeloAvaliacao.objects.filter(escola=pe.escola, versao=2).exists()


def test_so_enxerga_e_mexe_nos_modelos_da_propria_escola(client, pe):
    ligar(pe)
    da_rede = criar_modelo(
        pe.u.admin_a, pe.ano.pk, nome="Da rede", modalidade="nota_numerica", criterios=CRITERIOS
    )
    da_outra = criar_modelo(
        pe.u.admin_a,
        pe.ano.pk,
        nome="Da outra",
        modalidade="nota_numerica",
        escola_id=pe.outra.pk,
        criterios=CRITERIOS,
    )
    logar(client, pe.u.gestor_a1)
    html = client.get(url(pe)).content.decode()
    assert "Da rede" not in html and "Da outra" not in html
    for alvo in (da_rede, da_outra):
        r = client.post(url(pe), {"acao": "publicar", "ano": pe.ano.pk, "modelo": alvo.pk})
        assert r.status_code == 404
        alvo.refresh_from_db()
        assert alvo.estado == EstadoModelo.RASCUNHO


def test_telas_de_modelo_individual_respeitam_o_escopo(client, pe):
    ligar(pe)
    da_rede = criar_modelo(
        pe.u.admin_a, pe.ano.pk, nome="Da rede", modalidade="nota_numerica", criterios=CRITERIOS
    )
    da_outra = criar_modelo(
        pe.u.admin_a,
        pe.ano.pk,
        nome="Da outra",
        modalidade="nota_numerica",
        escola_id=pe.outra.pk,
        criterios=CRITERIOS,
    )
    propria = criar_modelo(
        pe.u.admin_a,
        pe.ano.pk,
        nome="Própria",
        modalidade="nota_numerica",
        escola_id=pe.escola.pk,
        criterios=CRITERIOS,
    )
    logar(client, pe.u.gestor_a1)
    for nome in ("modelo", "simulador"):
        assert client.get(reverse(f"portal:{nome}", args=[propria.pk])).status_code == 200
        assert client.get(reverse(f"portal:{nome}", args=[da_rede.pk])).status_code == 403
        assert client.get(reverse(f"portal:{nome}", args=[da_outra.pk])).status_code == 404
    r = client.post(
        reverse("portal:modelo", args=[propria.pk]),
        {"acao": "criterios", "criterios": "Prova - 6\nTrabalho - 4"},
    )
    assert r.status_code == 302 and propria.criterios.count() == 2
    ligar(pe, False)
    assert client.get(reverse("portal:modelo", args=[propria.pk])).status_code == 403


def test_gestor_nao_cria_modelo_da_rede_pela_tela_da_rede(client, pe):
    ligar(pe)
    logar(client, pe.u.gestor_a1)
    r = client.post(
        reverse("portal:modelos", args=[pe.ano.pk]),
        {"acao": "criar", "nome": "X", "modalidade": "nota_numerica", "criterios": "Prova - 10"},
    )
    assert r.status_code == 403 and not ModeloAvaliacao.objects.exists()


@pytest.mark.parametrize("extra", [{"disciplina": "lixo"}, {"etapa": "999999"}, {"nome": ""}])
def test_entradas_invalidas_sem_500(client, pe, extra):
    ligar(pe)
    logar(client, pe.u.gestor_a1)
    r = criar(client, pe, **extra)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not ModeloAvaliacao.objects.exists()
    r = client.post(url(pe), {"acao": "publicar", "modelo": "lixo", "ano": pe.ano.pk})
    assert r.status_code == 404
    assert client.get(url(pe), {"ano": "lixo"}).status_code == 200


def test_csrf_metodos_e_link_na_turma(client, pe):
    ligar(pe)
    c = Client(enforce_csrf_checks=True)
    logar(c, pe.u.gestor_a1)
    assert c.post(url(pe), {"acao": "criar"}).status_code == 403
    c2 = Client()
    logar(c2, pe.u.gestor_a1)
    assert c2.put(url(pe)).status_code == 405
    turma = reverse("portal:turma", args=[pe.t_a1.pk])
    assert url(pe) in c2.get(turma).content.decode()
    ligar(pe, False)
    assert url(pe) not in c2.get(turma).content.decode()
    logar(c2, pe.u.prof_a1)
    assert url(pe) not in c2.get(turma).content.decode()
