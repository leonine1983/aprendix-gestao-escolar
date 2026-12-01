"""Telas de avaliações por critério e de notas por avaliação."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.configuracao import criar_modelo, publicar_modelo
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import Avaliacao, NotaAvaliacao
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pa(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    m = criar_modelo(
        x.u.admin_a,
        x.ano.pk,
        nome="Critérios",
        modalidade="nota_numerica",
        criterios=[
            {"nome": "Prova", "pontuacao_maxima": "6"},
            {"nome": "Trabalho", "pontuacao_maxima": "4"},
        ],
    )
    publicar_modelo(x.u.admin_a, m.pk)
    x.prova, x.trabalho = list(m.criterios.order_by("id"))
    return x


def url(pa):
    return reverse("portal:avaliacoes", args=[pa.g_mat.pk])


def criar(client, pa, criterio=None, descricao="Prova 1", pontos="4,5", periodo=None):
    return client.post(
        url(pa),
        {
            "periodo": (periodo or pa.p1).pk,
            "acao": "criar",
            "criterio": (criterio or pa.prova).pk,
            "descricao": descricao,
            "pontuacao_maxima": pontos,
        },
    )


def test_acesso(client, pa):
    assert client.get(url(pa)).status_code == 302
    logar(client, pa.prof2)
    assert client.get(url(pa)).status_code == 403
    for quem in (pa.u.gestor_b1, pa.gestor_a2):
        logar(client, quem)
        assert client.get(url(pa)).status_code == 404


def test_disciplina_sem_criterios_mostra_aviso(client, _av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    logar(client, x.u.prof_a1)
    r = client.get(reverse("portal:avaliacoes", args=[x.g_mat.pk]))
    assert "não usa avaliações por critério" in r.content.decode()
    assert not Avaliacao.objects.exists()


def test_cria_lista_e_exclui(client, pa):
    logar(client, pa.u.prof_a1)
    r = criar(client, pa)
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    a = Avaliacao.objects.get()
    assert a.pontuacao_maxima == Decimal("4.50") and a.criterio_id == pa.prova.pk
    html = client.get(r["Location"]).content.decode()
    assert "Prova 1" in html and "Excluir" in html
    r = client.post(url(pa), {"periodo": pa.p1.pk, "acao": "excluir", "avaliacao": a.pk})
    assert r.status_code == 302 and not Avaliacao.objects.exists()


@pytest.mark.parametrize(
    "extra",
    [{"descricao": ""}, {"pontos": "0"}, {"pontos": "abc"}, {"pontos": "7"}, {"pontos": "-1"}],
)
def test_entradas_invalidas(client, pa, extra):
    logar(client, pa.u.prof_a1)
    r = criar(client, pa, **extra)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not Avaliacao.objects.exists()


def test_criterio_de_outro_modelo_ou_lixo(client, pa):
    logar(client, pa.u.prof_a1)
    r = client.post(
        url(pa),
        {
            "periodo": pa.p1.pk,
            "acao": "criar",
            "criterio": "lixo",
            "descricao": "x",
            "pontuacao_maxima": "1",
        },
    )
    assert r.status_code == 200 and not Avaliacao.objects.exists()


def test_nao_exclui_com_notas_nem_de_outra_disciplina(client, pa):
    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    client.post(reverse("portal:notas_avaliacao", args=[a.pk]), {f"n_{pa.m_joao.pk}": "3"})
    r = client.post(url(pa), {"periodo": pa.p1.pk, "acao": "excluir", "avaliacao": a.pk})
    assert r.status_code == 200 and "já tem notas" in r.content.decode()
    assert Avaliacao.objects.count() == 1
    r = client.post(url(pa), {"periodo": pa.p1.pk, "acao": "excluir", "avaliacao": "lixo"})
    assert r.status_code == 404


def test_periodo_fechado_bloqueia(client, pa):
    logar(client, pa.u.prof_a1)
    fechar_periodo(pa.u.gestor_a1, pa.t_a1.pk, pa.p1.pk, permitir_pendencias=True)
    r = criar(client, pa)
    assert r.status_code == 200 and "fechado" in r.content.decode()
    assert not Avaliacao.objects.exists()


def test_lanca_notas_da_avaliacao(client, pa):
    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    u = reverse("portal:notas_avaliacao", args=[a.pk])
    assert pa.m_joao.estudante.nome_completo in client.get(u).content.decode()
    r = client.post(u, {f"n_{pa.m_joao.pk}": "4", f"n_{pa.m_maria.pk}": "2,5"})
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert NotaAvaliacao.objects.get(matricula=pa.m_maria).valor == Decimal("2.50")
    assert "Notas salvas." in client.get(r["Location"]).content.decode()
    assert client.post(u, {f"n_{pa.m_joao.pk}": ""}).status_code == 302  # vazio não apaga
    assert NotaAvaliacao.objects.count() == 2


def test_tudo_ou_nada_e_limite_da_avaliacao(client, pa):
    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    u = reverse("portal:notas_avaliacao", args=[a.pk])
    r = client.post(u, {f"n_{pa.m_joao.pk}": "4", f"n_{pa.m_maria.pk}": "5"})  # 5 > 4,5
    html = r.content.decode()
    assert r.status_code == 200 and 'role="alert"' in html and 'value="5"' in html
    assert not NotaAvaliacao.objects.exists()


def test_notas_acesso_csrf_e_ids(client, pa):
    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    u = reverse("portal:notas_avaliacao", args=[a.pk])
    logar(client, pa.prof2)
    assert client.get(u).status_code == 403
    logar(client, pa.u.gestor_b1)
    assert client.get(u).status_code == 404
    assert client.get(reverse("portal:notas_avaliacao", args=[999999])).status_code == 404
    c = Client(enforce_csrf_checks=True)
    logar(c, pa.u.prof_a1)
    assert c.post(u, {f"n_{pa.m_joao.pk}": "1"}).status_code == 403
    cl = Client()
    logar(cl, pa.u.prof_a1)
    assert cl.put(u).status_code == 405
    dados = {f"n_{pa.m_joao.pk}": "1", "n_999999": "1", "n_abc": "1"}
    assert cl.post(u, dados).status_code == 302
    assert NotaAvaliacao.objects.count() == 1


def test_periodo_invalido_na_url_e_acao_invalida(client, pa):
    logar(client, pa.u.prof_a1)
    assert client.get(url(pa), {"periodo": "lixo"}).status_code == 200
    r = client.post(url(pa), {"periodo": pa.p1.pk, "acao": "x"})
    assert r.status_code == 200 and "Ação inválida" in r.content.decode()


def editar(client, pa, av, periodo=None, **campos):
    return client.post(
        url(pa),
        {"periodo": (periodo or pa.p1).pk, "acao": "editar", "avaliacao": av, **campos},
    )


def test_edita_descricao_e_pontos_e_audita(client, pa):
    from apps.auditoria.models import RegistroAuditoria

    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    r = editar(client, pa, a.pk, descricao="  Prova  final ", pontuacao_maxima="5,5")
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    a.refresh_from_db()
    assert a.descricao == "Prova final" and a.pontuacao_maxima == Decimal("5.50")
    reg = RegistroAuditoria.objects.get(acao="avaliacao.editada")
    assert reg.antes["descricao"] == "Prova 1" and reg.depois["pontuacao_maxima"] == "5.50"
    editar(client, pa, a.pk, descricao="Prova final", pontuacao_maxima="5,5")  # nada mudou
    assert RegistroAuditoria.objects.filter(acao="avaliacao.editada").count() == 1


def test_com_notas_so_a_descricao_muda(client, pa):
    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    client.post(reverse("portal:notas_avaliacao", args=[a.pk]), {f"n_{pa.m_joao.pk}": "3"})
    r = editar(client, pa, a.pk, descricao="Renomeada", pontuacao_maxima="5")
    assert r.status_code == 200 and "já tem notas" in r.content.decode()
    a.refresh_from_db()
    assert a.descricao == "Prova 1" and a.pontuacao_maxima == Decimal("4.50")
    assert editar(client, pa, a.pk, descricao="Renomeada").status_code == 302  # sem pontos
    a.refresh_from_db()
    assert a.descricao == "Renomeada"
    html = client.get(url(pa), {"periodo": pa.p1.pk}).content.decode()
    assert f'id="ep{a.pk}"' not in html and f'id="ed{a.pk}"' in html


def test_nao_estoura_o_criterio_nem_repete_descricao(client, pa):
    logar(client, pa.u.prof_a1)
    criar(client, pa, descricao="A", pontos="4")
    criar(client, pa, descricao="B", pontos="2")
    a, b = Avaliacao.objects.order_by("id")
    r = editar(client, pa, a.pk, pontuacao_maxima="4,5")  # 4,5 + 2 > 6
    assert r.status_code == 200 and "nas outras avaliações" in r.content.decode()
    assert editar(client, pa, a.pk, pontuacao_maxima="4").status_code == 302  # igual: ok
    r = editar(client, pa, b.pk, descricao="a")
    assert r.status_code == 200 and "Já existe" in r.content.decode()
    assert editar(client, pa, a.pk, pontuacao_maxima="3").status_code == 302  # diminuir cabe
    a.refresh_from_db()
    assert a.pontuacao_maxima == Decimal("3.00")


@pytest.mark.parametrize(
    "campos",
    [
        {"descricao": ""},
        {"descricao": "x" * 121},
        {"pontuacao_maxima": "0"},
        {"pontuacao_maxima": "abc"},
        {"pontuacao_maxima": "-1"},
    ],
)
def test_edicao_invalida_nao_altera(client, pa, campos):
    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    r = editar(client, pa, a.pk, **campos)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    a.refresh_from_db()
    assert a.descricao == "Prova 1" and a.pontuacao_maxima == Decimal("4.50")


def test_edicao_bloqueada_por_periodo_fechado_acesso_e_ids(client, pa):
    logar(client, pa.u.prof_a1)
    criar(client, pa)
    a = Avaliacao.objects.get()
    for ruim in ("lixo", "999999", ""):
        assert editar(client, pa, ruim, descricao="X").status_code == 404
    logar(client, pa.prof2)
    assert editar(client, pa, a.pk, descricao="X").status_code == 403
    logar(client, pa.u.gestor_b1)
    assert editar(client, pa, a.pk, descricao="X").status_code == 404
    logar(client, pa.u.prof_a1)
    assert (
        editar(client, pa, a.pk, periodo=pa.p2, descricao="X").status_code == 404
    )  # outro período
    fechar_periodo(pa.u.gestor_a1, pa.t_a1.pk, pa.p1.pk, permitir_pendencias=True)
    r = editar(client, pa, a.pk, descricao="X")
    assert r.status_code == 200 and "fechado" in r.content.decode()
    a.refresh_from_db()
    assert a.descricao == "Prova 1"
