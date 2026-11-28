"""Tela de escalas: só administrador da rede, CSRF, formato dos níveis e escala em uso."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.models import EscalaAvaliativa
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import conceitos

pytestmark = pytest.mark.django_db

NIVEIS = "D - Desenvolvido\nE - Em desenvolvimento\nN - Ainda não"


@pytest.fixture
def pe(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(pe, rede=None):
    return reverse("portal:escalas", args=[(rede or pe.rede_a).pk])


def criar(client, pe, nome="Minha escala", tipo="conceito", niveis=NIVEIS):
    return client.post(url(pe), {"acao": "criar", "nome": nome, "tipo": tipo, "niveis": niveis})


def test_acesso(client, pe):
    assert client.get(url(pe)).status_code == 302
    for quem in (pe.u.gestor_a1, pe.sec_a1, pe.u.prof_a1):
        logar(client, quem)
        assert client.get(url(pe)).status_code == 403, quem
        assert criar(client, pe).status_code == 403
    assert not EscalaAvaliativa.objects.exists()
    logar(client, pe.u.gestor_b1)
    assert client.get(url(pe)).status_code == 404
    logar(client, pe.u.admin_a)
    assert client.get(url(pe)).status_code == 200
    assert client.get(url(pe, pe.rede_b)).status_code == 404


def test_cria_escala_e_mostra(client, pe):
    logar(client, pe.u.admin_a)
    r = criar(client, pe)
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    e = EscalaAvaliativa.objects.get()
    assert [n.sigla for n in e.niveis.order_by("ordem")] == ["D", "E", "N"]
    html = client.get(r["Location"]).content.decode()
    assert "Minha escala" in html and "Em desenvolvimento" in html


@pytest.mark.parametrize(
    "niveis",
    [
        "",
        "D - Só um",
        "D Desenvolvido\nE - Em desenvolvimento",
        "D - A\nd - B",
        "D - A\nE - " + "x" * 101,
        "\n".join(f"S{i} - Nível {i}" for i in range(11)),
    ],
)
def test_niveis_invalidos_nao_criam(client, pe, niveis):
    logar(client, pe.u.admin_a)
    r = criar(client, pe, niveis=niveis)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not EscalaAvaliativa.objects.exists()


def test_nome_tipo_e_duplicidade(client, pe):
    logar(client, pe.u.admin_a)
    assert criar(client, pe, nome="").status_code == 200
    assert criar(client, pe, tipo="outro").status_code == 200
    assert criar(client, pe).status_code == 302
    r = criar(client, pe)
    assert r.status_code == 200 and "Já existe" in r.content.decode()
    assert EscalaAvaliativa.objects.count() == 1


def test_substitui_niveis_de_escala_livre(client, pe):
    logar(client, pe.u.admin_a)
    criar(client, pe)
    e = EscalaAvaliativa.objects.get()
    r = client.post(url(pe), {"acao": "niveis", "escala": e.pk, "niveis": "A - Alto\nB - Baixo"})
    assert r.status_code == 302
    assert [n.sigla for n in e.niveis.order_by("ordem")] == ["A", "B"]


def test_escala_em_uso_nao_muda_e_aparece_travada(client, pe):
    modelo, _ = conceitos(pe)
    logar(client, pe.u.admin_a)
    r = client.post(
        url(pe), {"acao": "niveis", "escala": modelo.escala_id, "niveis": "A - Alto\nB - Baixo"}
    )
    assert r.status_code == 200 and "já é usada" in r.content.decode()
    assert EscalaAvaliativa.objects.get().niveis.count() == 3
    assert "não podem mais mudar" in client.get(url(pe)).content.decode()


def test_nao_altera_escala_de_outra_rede(client, pe):
    from apps.avaliacao.configuracao import criar_escala

    alheia = criar_escala(
        pe.u.superuser,
        pe.rede_b.pk,
        "Alheia",
        "conceito",
        [{"sigla": "A", "descricao": "Alto"}, {"sigla": "B", "descricao": "Baixo"}],
    )
    logar(client, pe.u.admin_a)
    r = client.post(url(pe), {"acao": "niveis", "escala": alheia.pk, "niveis": "X - Um\nY - Dois"})
    assert r.status_code == 404
    assert [n.sigla for n in alheia.niveis.order_by("ordem")] == ["A", "B"]


def test_acao_invalida_csrf_e_metodo(pe):
    cl = Client()
    logar(cl, pe.u.admin_a)
    assert cl.post(url(pe), {"acao": "x"}).status_code == 200
    assert cl.put(url(pe)).status_code == 405
    c = Client(enforce_csrf_checks=True)
    logar(c, pe.u.admin_a)
    assert criar(c, pe).status_code == 403
    assert not EscalaAvaliativa.objects.exists()


def test_id_de_escala_nao_numerico_e_404_e_nao_quebra(client, pe):
    logar(client, pe.u.admin_a)
    r = client.post(url(pe), {"acao": "niveis", "escala": "lixo", "niveis": "A - Alto\nB - Baixo"})
    assert r.status_code == 404
