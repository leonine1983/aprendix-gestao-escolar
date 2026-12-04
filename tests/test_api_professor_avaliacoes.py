"""API do professor: avaliações por critério e notas por avaliação (mesmas travas do portal)."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import criar_modelo, publicar_modelo
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import Avaliacao, NotaAvaliacao
from tests.helpers import logar, token_para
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


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="professor"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def enviar(c, metodo, caminho, corpo):
    return getattr(c, metodo)(caminho, json.dumps(corpo), content_type="application/json")


def nova(pa, c=None, pontos="4.5", descricao="Prova 1", criterio=None, periodo=None):
    c = c or api(pa.u.prof_a1)
    return enviar(
        c,
        "post",
        url("prof_avaliacoes", pa.g_mat.pk),
        {
            "periodo": (periodo or pa.p1).pk,
            "criterio": (criterio or pa.prova).pk,
            "descricao": descricao,
            "pontuacao_maxima": pontos,
        },
    )


def lista(pa, c=None, periodo=None):
    c = c or api(pa.u.prof_a1)
    return c.get(url("prof_avaliacoes", pa.g_mat.pk), {"periodo": (periodo or pa.p1).pk})


# --- criar / listar ------------------------------------------------------------------------------


def test_cria_e_lista(pa):
    r = nova(pa)
    assert r.status_code == 201
    b = r.json()
    assert b["pontuacao_maxima"] == "4.50" and b["notas_lancadas"] == 0
    assert b["criterio_nome"] == "Prova" and b["descricao"] == "Prova 1"
    a = Avaliacao.objects.get()
    assert a.pk == b["id"] and a.turma_disciplina_id == pa.g_mat.pk
    r = lista(pa)
    assert r.status_code == 200 and r.json()["total"] == 1
    assert r.json()["resultados"][0]["id"] == a.pk
    assert RegistroAuditoria.objects.exists()


def test_lista_exige_periodo_valido(pa):
    c = api(pa.u.prof_a1)
    assert c.get(url("prof_avaliacoes", pa.g_mat.pk)).status_code == 400
    assert c.get(url("prof_avaliacoes", pa.g_mat.pk), {"periodo": "abc"}).status_code == 400


def test_lista_so_do_periodo_pedido(pa):
    nova(pa)
    nova(pa, descricao="Bim 2", periodo=pa.p2)
    assert lista(pa).json()["total"] == 1
    assert lista(pa, periodo=pa.p2).json()["resultados"][0]["descricao"] == "Bim 2"


@pytest.mark.parametrize(
    "extra",
    [
        {"descricao": ""},
        {"descricao": "x" * 121},
        {"pontos": "0"},
        {"pontos": "-1"},
        {"pontos": "abc"},
        {"pontos": "7"},
    ],
)
def test_entradas_invalidas(pa, extra):
    r = nova(pa, **extra)
    assert r.status_code == 400
    assert r.json()["codigo"]
    assert not Avaliacao.objects.exists()


def test_campos_ausentes_e_criterio_inexistente(pa):
    c = api(pa.u.prof_a1)
    r = enviar(c, "post", url("prof_avaliacoes", pa.g_mat.pk), {"descricao": "x"})
    assert r.status_code == 400 and not Avaliacao.objects.exists()
    r = enviar(
        c,
        "post",
        url("prof_avaliacoes", pa.g_mat.pk),
        {"periodo": pa.p1.pk, "criterio": 999999, "descricao": "x", "pontuacao_maxima": "1"},
    )
    assert r.status_code == 400 and not Avaliacao.objects.exists()


def test_periodo_fechado_bloqueia(pa):
    fechar_periodo(pa.u.gestor_a1, pa.t_a1.pk, pa.p1.pk, permitir_pendencias=True)
    r = nova(pa)
    assert r.status_code == 400 and "fechado" in str(r.json()["detalhes"])
    assert not Avaliacao.objects.exists()


def test_disciplina_sem_criterios_nao_cria(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    r = enviar(
        api(x.u.prof_a1),
        "post",
        url("prof_avaliacoes", x.g_mat.pk),
        {"periodo": x.p1.pk, "criterio": 1, "descricao": "x", "pontuacao_maxima": "1"},
    )
    assert r.status_code == 400
    assert not Avaliacao.objects.exists()


# --- editar / excluir ----------------------------------------------------------------------------


def test_edita_descricao_e_pontos(pa):
    a_id = nova(pa).json()["id"]
    r = enviar(
        api(pa.u.prof_a1),
        "patch",
        url("prof_avaliacao", a_id),
        {"descricao": "Nova", "pontuacao_maxima": "5"},
    )
    assert r.status_code == 200
    assert r.json()["descricao"] == "Nova" and r.json()["pontuacao_maxima"] == "5.00"
    a = Avaliacao.objects.get()
    assert a.descricao == "Nova" and a.pontuacao_maxima == Decimal("5.00")


def test_edicao_vazia_e_rejeitada(pa):
    a_id = nova(pa).json()["id"]
    r = enviar(api(pa.u.prof_a1), "patch", url("prof_avaliacao", a_id), {})
    assert r.status_code == 400


def test_pontuacao_nao_muda_com_notas(pa):
    c = api(pa.u.prof_a1)
    a_id = nova(pa).json()["id"]
    enviar(
        c,
        "put",
        url("prof_avaliacao_notas", a_id),
        {"notas": [{"matricula": pa.m_joao.pk, "valor": "3"}]},
    )
    r = enviar(c, "patch", url("prof_avaliacao", a_id), {"pontuacao_maxima": "5"})
    assert r.status_code == 400
    assert Avaliacao.objects.get().pontuacao_maxima == Decimal("4.50")


def test_exclui_sem_notas_e_nao_exclui_com_notas(pa):
    c = api(pa.u.prof_a1)
    a_id = nova(pa).json()["id"]
    enviar(
        c,
        "put",
        url("prof_avaliacao_notas", a_id),
        {"notas": [{"matricula": pa.m_joao.pk, "valor": "3"}]},
    )
    r = c.delete(url("prof_avaliacao", a_id))
    assert r.status_code == 400 and "já tem notas" in str(r.json()["detalhes"])
    assert Avaliacao.objects.count() == 1
    enviar(
        c,
        "put",
        url("prof_avaliacao_notas", a_id),
        {"notas": [{"matricula": pa.m_joao.pk, "valor": None}]},
    )
    r = c.delete(url("prof_avaliacao", a_id))
    assert r.status_code == 204 and not Avaliacao.objects.exists()


# --- notas ---------------------------------------------------------------------------------------


def test_lanca_corrige_apaga_notas(pa):
    c = api(pa.u.prof_a1)
    a_id = nova(pa).json()["id"]
    u = url("prof_avaliacao_notas", a_id)
    r = enviar(
        c,
        "put",
        u,
        {
            "notas": [
                {"matricula": pa.m_joao.pk, "valor": "4"},
                {"matricula": pa.m_maria.pk, "valor": "2.5"},
            ]
        },
    )
    assert r.status_code == 200
    b = r.json()
    assert b["pontuacao_maxima"] == "4.50"
    assert {n["matricula"]: n["valor"] for n in b["notas"]} == {
        pa.m_joao.pk: "4.00",
        pa.m_maria.pk: "2.50",
    }
    assert c.get(u).json() == b
    enviar(c, "put", u, {"notas": [{"matricula": pa.m_maria.pk, "valor": None}]})
    assert list(NotaAvaliacao.objects.values_list("matricula_id", flat=True)) == [pa.m_joao.pk]
    assert lista(pa).json()["resultados"][0]["notas_lancadas"] == 1


def test_nota_acima_do_maximo_nao_grava_nada(pa):
    c = api(pa.u.prof_a1)
    a_id = nova(pa).json()["id"]
    r = enviar(
        c,
        "put",
        url("prof_avaliacao_notas", a_id),
        {
            "notas": [
                {"matricula": pa.m_joao.pk, "valor": "4"},
                {"matricula": pa.m_maria.pk, "valor": "4.6"},
            ]
        },
    )
    assert r.status_code == 400
    assert not NotaAvaliacao.objects.exists()


@pytest.mark.parametrize(
    "notas",
    [
        [],
        [{"matricula": 1, "valor": "1"}, {"matricula": 1, "valor": "2"}],
        [{"matricula": 1, "valor": "-1"}],
        [{"matricula": 1, "valor": "abc"}],
        [{"matricula": 1}],
        [{"matricula": "x", "valor": "1"}],
    ],
)
def test_notas_invalidas(pa, notas):
    a_id = nova(pa).json()["id"]
    r = enviar(api(pa.u.prof_a1), "put", url("prof_avaliacao_notas", a_id), {"notas": notas})
    assert r.status_code == 400
    assert not NotaAvaliacao.objects.exists()


def test_matricula_de_outra_turma_e_recusada(pa):
    a_id = nova(pa).json()["id"]
    outra = pa.m_joao.pk + 9999
    r = enviar(
        api(pa.u.prof_a1),
        "put",
        url("prof_avaliacao_notas", a_id),
        {"notas": [{"matricula": outra, "valor": "1"}]},
    )
    assert r.status_code == 400
    assert not NotaAvaliacao.objects.exists()


def test_notas_com_periodo_fechado(pa):
    c = api(pa.u.prof_a1)
    a_id = nova(pa).json()["id"]
    fechar_periodo(pa.u.gestor_a1, pa.t_a1.pk, pa.p1.pk, permitir_pendencias=True)
    r = enviar(
        c,
        "put",
        url("prof_avaliacao_notas", a_id),
        {"notas": [{"matricula": pa.m_joao.pk, "valor": "1"}]},
    )
    assert r.status_code == 400 and "fechado" in str(r.json()["detalhes"])
    assert not NotaAvaliacao.objects.exists()


# --- segurança -----------------------------------------------------------------------------------


def todas(pa, a_id):
    g = pa.g_mat.pk
    return [
        ("get", url("prof_avaliacoes", g) + f"?periodo={pa.p1.pk}", None),
        (
            "post",
            url("prof_avaliacoes", g),
            {
                "periodo": pa.p1.pk,
                "criterio": pa.prova.pk,
                "descricao": "x",
                "pontuacao_maxima": "1",
            },
        ),
        ("patch", url("prof_avaliacao", a_id), {"descricao": "hack"}),
        ("delete", url("prof_avaliacao", a_id), None),
        ("get", url("prof_avaliacao_notas", a_id), None),
        (
            "put",
            url("prof_avaliacao_notas", a_id),
            {"notas": [{"matricula": pa.m_joao.pk, "valor": "1"}]},
        ),
    ]


def chamar(c, metodo, caminho, corpo):
    if corpo is None:
        return getattr(c, metodo)(caminho)
    return enviar(c, metodo, caminho, corpo)


def test_idor_outro_professor_e_outra_rede_recebem_404_ou_403(pa):
    a_id = nova(pa).json()["id"]
    antes = Avaliacao.objects.count()
    for quem in (pa.prof2, pa.u.gestor_b1, pa.gestor_a2):
        for metodo, caminho, corpo in todas(pa, a_id):
            r = chamar(api(quem), metodo, caminho, corpo)
            assert r.status_code in (403, 404), (quem, metodo, caminho, r.status_code)
    assert Avaliacao.objects.count() == antes
    assert Avaliacao.objects.get().descricao == "Prova 1"
    assert not NotaAvaliacao.objects.exists()


def test_sem_credencial_e_escopo_errado(pa):
    a_id = nova(pa).json()["id"]
    for metodo, caminho, corpo in todas(pa, a_id):
        assert chamar(Client(), metodo, caminho, corpo).status_code in (401, 403)
        for escopo in ("perfil", "responsavel"):
            r = chamar(api(pa.u.prof_a1, escopo), metodo, caminho, corpo)
            assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    assert Avaliacao.objects.get().descricao == "Prova 1"


def test_sessao_exige_csrf_nas_escritas(pa):
    a_id = nova(pa).json()["id"]
    c = Client(enforce_csrf_checks=True)
    logar(c, pa.u.prof_a1)
    r = enviar(c, "patch", url("prof_avaliacao", a_id), {"descricao": "hack"})
    assert r.status_code == 403
    r = c.delete(url("prof_avaliacao", a_id))
    assert r.status_code == 403
    assert Avaliacao.objects.get().descricao == "Prova 1"


def test_respostas_sem_cache(pa):
    a_id = nova(pa).json()["id"]
    r = api(pa.u.prof_a1).get(url("prof_avaliacao_notas", a_id))
    assert "no-store" in r["Cache-Control"]
