"""Tela de lançamento de notas: acesso, CSRF, tudo-ou-nada, travas e criterios."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import criar_modelo, publicar_modelo
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import Nota
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pn(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(pn):
    return reverse("portal:notas", args=[pn.g_mat.pk])


def corpo(pn, joao="8", maria="6,5", periodo=None):
    return {
        "periodo": (periodo or pn.p1).pk,
        f"n_{pn.m_joao.pk}": joao,
        f"n_{pn.m_maria.pk}": maria,
    }


def test_acesso(client, pn):
    assert client.get(url(pn)).status_code == 302
    logar(client, pn.prof2)
    assert client.get(url(pn)).status_code == 403
    logar(client, pn.u.gestor_b1)
    assert client.get(url(pn)).status_code == 404
    logar(client, pn.gestor_a2)
    assert client.get(url(pn)).status_code == 404


def test_tela_pede_periodo_e_mostra_estudantes(client, pn):
    logar(client, pn.u.prof_a1)
    assert "Escolha um período" in client.get(url(pn)).content.decode()
    html = client.get(url(pn), {"periodo": pn.p1.pk}).content.decode()
    assert pn.m_joao.estudante.nome_completo in html and "csrfmiddlewaretoken" in html


def test_salva_com_virgula_e_recarrega(client, pn):
    logar(client, pn.u.prof_a1)
    r = client.post(url(pn), corpo(pn))
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert Nota.objects.get(matricula=pn.m_maria).valor == Decimal("6.50")
    html = client.get(r["Location"]).content.decode()
    assert "Notas salvas." in html and "6,50" in html
    client.post(url(pn), corpo(pn, joao="9"))
    assert Nota.objects.get(matricula=pn.m_joao).valor == Decimal("9.00")
    assert RegistroAuditoria.objects.filter(acao="nota.lancada").count() == 3


def test_tudo_ou_nada_com_valor_invalido(client, pn):
    logar(client, pn.u.prof_a1)
    r = client.post(url(pn), corpo(pn, joao="8", maria="11"))
    html = r.content.decode()
    assert r.status_code == 200 and 'role="alert"' in html and "entre 0 e 10" in html
    assert 'value="11"' in html and 'value="8"' in html  # preserva o digitado
    assert not Nota.objects.exists()  # a nota válida do João também não ficou


@pytest.mark.parametrize("valor", ["abc", "-1", "7,555", "NaN", "Infinity"])
def test_valores_invalidos(client, pn, valor):
    logar(client, pn.u.prof_a1)
    assert client.post(url(pn), corpo(pn, joao=valor)).status_code == 200
    assert not Nota.objects.exists()


def test_campo_vazio_e_ignorado_e_nao_apaga(client, pn):
    logar(client, pn.u.prof_a1)
    client.post(url(pn), corpo(pn))
    assert client.post(url(pn), corpo(pn, joao="", maria="")).status_code == 302
    assert Nota.objects.count() == 2


def test_periodo_fechado_e_periodo_de_outro_ano(client, pn):
    logar(client, pn.u.prof_a1)
    fechar_periodo(pn.u.gestor_a1, pn.t_a1.pk, pn.p1.pk, permitir_pendencias=True)
    r = client.post(url(pn), corpo(pn))
    assert r.status_code == 200 and "fechado" in r.content.decode()
    r = client.post(url(pn), corpo(pn, periodo=pn.p_outro_ano))
    assert r.status_code == 200 and not Nota.objects.exists()  # período inexistente para a turma


def test_csrf_obrigatorio(pn):
    c = Client(enforce_csrf_checks=True)
    logar(c, pn.u.prof_a1)
    assert c.post(url(pn), corpo(pn)).status_code == 403
    assert not Nota.objects.exists()


def test_ids_estranhos_no_corpo_sao_ignorados(client, pn):
    logar(client, pn.u.prof_a1)
    dados = corpo(pn)
    dados["n_999999"] = "10"
    assert client.post(url(pn), dados).status_code == 302
    assert Nota.objects.count() == 2


def test_disciplina_por_criterio_nao_aceita_lancamento_direto(client, pn):
    m = criar_modelo(
        pn.u.admin_a,
        pn.ano.pk,
        nome="Critérios",
        modalidade="nota_numerica",
        criterios=[{"nome": "Tudo", "pontuacao_maxima": "10"}],
    )
    publicar_modelo(pn.u.admin_a, m.pk)
    logar(client, pn.u.prof_a1)
    r = client.get(url(pn), {"periodo": pn.p1.pk})
    assert (
        "avaliações por critério" in r.content.decode()
        and '<input type="text"' not in r.content.decode()
    )
    assert client.post(url(pn), corpo(pn)).status_code == 200
    assert not Nota.objects.exists()


def test_periodo_invalido_na_url(client, pn):
    logar(client, pn.u.prof_a1)
    r = client.get(url(pn), {"periodo": "lixo"})
    assert r.status_code == 200 and "Escolha um período" in r.content.decode()
    assert client.post(url(pn), {"periodo": "lixo"}).status_code == 200
