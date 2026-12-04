"""API do professor: modo de lançamento e notas diretas (mesmas travas do portal)."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import criar_modelo, publicar_modelo
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import Nota
from tests.helpers import logar, token_para
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pn(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="professor"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def put(c, caminho, corpo):
    return c.put(caminho, json.dumps(corpo), content_type="application/json")


def corpo(pn, joao="8", maria="6.5", periodo=None):
    return {
        "periodo": (periodo or pn.p1).pk,
        "notas": [
            {"matricula": pn.m_joao.pk, "valor": joao},
            {"matricula": pn.m_maria.pk, "valor": maria},
        ],
    }


def com_criterios(pn):
    m = criar_modelo(
        pn.u.admin_a,
        pn.ano.pk,
        nome="Critérios",
        modalidade="nota_numerica",
        criterios=[{"nome": "Tudo", "pontuacao_maxima": "10"}],
    )
    publicar_modelo(pn.u.admin_a, m.pk)
    return m


# --- modo de lançamento --------------------------------------------------------------------------


def test_modo_direto_lista_periodos_sem_criterios(pn):
    r = api(pn.u.prof_a1).get(url("prof_lancamento", pn.g_mat.pk))
    assert r.status_code == 200
    b = r.json()
    assert b["lancamento"] == "direto" and b["criterios"] == []
    assert [p["id"] for p in b["periodos"]][:2] == [pn.p1.pk, pn.p2.pk]
    assert all(p["fechado"] is False for p in b["periodos"])


def test_modo_criterios_traz_os_criterios_e_periodo_fechado(pn):
    com_criterios(pn)
    fechar_periodo(pn.u.gestor_a1, pn.t_a1.pk, pn.p1.pk, permitir_pendencias=True)
    b = api(pn.u.prof_a1).get(url("prof_lancamento", pn.g_mat.pk)).json()
    assert b["lancamento"] == "criterios"
    assert [(c["nome"], c["pontuacao_maxima"]) for c in b["criterios"]] == [("Tudo", "10.00")]
    assert {p["id"]: p["fechado"] for p in b["periodos"]}[pn.p1.pk] is True
    assert {p["id"]: p["fechado"] for p in b["periodos"]}[pn.p2.pk] is False


# --- notas diretas -------------------------------------------------------------------------------


def test_lancar_ler_e_corrigir_notas_com_auditoria(pn):
    c = api(pn.u.prof_a1)
    r = put(c, url("prof_notas", pn.g_mat.pk), corpo(pn))
    assert r.status_code == 200
    assert Nota.objects.get(matricula=pn.m_maria).valor == Decimal("6.50")
    lido = c.get(url("prof_notas", pn.g_mat.pk) + f"?periodo={pn.p1.pk}").json()
    assert {(n["matricula"], n["valor"]) for n in lido["notas"]} == {
        (pn.m_joao.pk, "8.00"),
        (pn.m_maria.pk, "6.50"),
    }
    assert put(c, url("prof_notas", pn.g_mat.pk), corpo(pn, joao="9")).status_code == 200
    assert Nota.objects.get(matricula=pn.m_joao).valor == Decimal("9.00")
    assert RegistroAuditoria.objects.filter(acao="nota.lancada").count() == 3  # 2 + 1 mudança
    reg = RegistroAuditoria.objects.filter(acao="nota.lancada").first()
    assert reg.ip == "127.0.0.1"


def test_tudo_ou_nada_quando_uma_nota_e_recusada(pn):
    # 11 passa no serializer? Não: o limite 0..10 vale antes. Usa matrícula de fora da turma
    # (o serviço recusa) para provar o desfazer do lote.
    c = api(pn.u.prof_a1)
    ruim = corpo(pn)
    ruim["notas"].append({"matricula": 987654, "valor": "5"})
    r = put(c, url("prof_notas", pn.g_mat.pk), ruim)
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
    assert not Nota.objects.exists()


@pytest.mark.parametrize(
    "mudanca",
    [
        {"periodo": 0},
        {"periodo": "x"},
        {"periodo": 999999},
        {"notas": []},
        {"notas": [{"matricula": 1, "valor": "11"}]},
        {"notas": [{"matricula": 1, "valor": "-1"}]},
        {"notas": [{"matricula": 1, "valor": "abc"}]},
        {"notas": [{"matricula": 1, "valor": "7.555"}]},
        {"notas": [{"matricula": 1, "valor": None}]},
        {"notas": [{"matricula": 1}]},
        {"notas": "x"},
    ],
)
def test_entradas_invalidas_dao_400_e_nao_gravam(pn, mudanca):
    r = put(api(pn.u.prof_a1), url("prof_notas", pn.g_mat.pk), {**corpo(pn), **mudanca})
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
    assert not Nota.objects.exists()


def test_periodo_de_outro_ano_e_recusado(pn):
    from apps.estrutura_academica.services import configurar_periodos

    outro = configurar_periodos(pn.u.admin_a, pn.ano_prox.pk, "bimestral")[0]
    r = put(api(pn.u.prof_a1), url("prof_notas", pn.g_mat.pk), corpo(pn, periodo=outro))
    assert r.status_code == 400 and not Nota.objects.exists()


def test_matricula_repetida_e_recusada(pn):
    m = {"matricula": pn.m_joao.pk, "valor": "8"}
    r = put(
        api(pn.u.prof_a1), url("prof_notas", pn.g_mat.pk), {"periodo": pn.p1.pk, "notas": [m, m]}
    )
    assert r.status_code == 400 and not Nota.objects.exists()


def test_leitura_exige_periodo_valido(pn):
    c = api(pn.u.prof_a1)
    assert c.get(url("prof_notas", pn.g_mat.pk)).status_code == 400
    assert c.get(url("prof_notas", pn.g_mat.pk) + "?periodo=lixo").status_code == 400
    assert c.get(url("prof_notas", pn.g_mat.pk) + "?periodo=999999").status_code == 400


def test_periodo_fechado_bloqueia_ate_a_gestao(pn):
    fechar_periodo(pn.u.gestor_a1, pn.t_a1.pk, pn.p1.pk, permitir_pendencias=True)
    for quem in (pn.u.prof_a1, pn.u.gestor_a1):
        r = put(api(quem), url("prof_notas", pn.g_mat.pk), corpo(pn))
        assert r.status_code == 400, quem
    assert not Nota.objects.exists()


def test_disciplina_por_criterio_recusa_lancamento_e_leitura_diretos(pn):
    com_criterios(pn)
    c = api(pn.u.prof_a1)
    r = put(c, url("prof_notas", pn.g_mat.pk), corpo(pn))
    assert r.status_code == 400 and "critério" in json.dumps(r.json(), ensure_ascii=False)
    assert c.get(url("prof_notas", pn.g_mat.pk) + f"?periodo={pn.p1.pk}").status_code == 400
    assert not Nota.objects.exists()


# --- IDOR / escopo / sessão -------------------------------------------------------------------------


@pytest.mark.parametrize("nome", ["prof_lancamento", "prof_notas"])
def test_outro_professor_403_outra_escola_404_inexistente_404(pn, nome):
    assert api(pn.prof2).get(url(nome, pn.g_mat.pk) + f"?periodo={pn.p1.pk}").status_code == 403
    assert api(pn.u.gestor_b1).get(url(nome, pn.g_mat.pk)).status_code == 404
    assert api(pn.gestor_a2).get(url(nome, pn.g_mat.pk)).status_code == 404
    assert api(pn.u.prof_a1).get(url(nome, 999999)).status_code == 404
    r = put(api(pn.prof2), url("prof_notas", pn.g_mat.pk), corpo(pn))
    assert r.status_code == 403 and not Nota.objects.exists()


def test_coordenador_so_lanca_com_a_chave_da_rede(pn):
    from apps.avaliacao.configuracao import atualizar_configuracao
    from apps.instituicoes.models import Papel, Vinculo

    Vinculo.objects.create(usuario=pn.prof2, papel=Papel.COORDENADOR, rede=pn.rede_a, escola=pn.a1)
    c = api(pn.prof2)
    assert put(c, url("prof_notas", pn.g_mat.pk), corpo(pn)).status_code == 403
    atualizar_configuracao(pn.u.admin_a, pn.rede_a.pk, coordenador_pode_lancar=True)
    assert put(c, url("prof_notas", pn.g_mat.pk), corpo(pn)).status_code == 200
    assert Nota.objects.count() == 2


@pytest.mark.parametrize("nome", ["prof_lancamento", "prof_notas"])
def test_escopo_errado_e_sem_credencial(pn, nome):
    for escopo in ("perfil", "responsavel"):
        r = api(pn.u.prof_a1, escopo).get(url(nome, pn.g_mat.pk) + f"?periodo={pn.p1.pk}")
        assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    assert Client().get(url(nome, pn.g_mat.pk)).status_code == 401


def test_sessao_exige_csrf_para_escrever(pn):
    c = Client(enforce_csrf_checks=True)
    logar(c, pn.u.prof_a1)
    assert put(c, url("prof_notas", pn.g_mat.pk), corpo(pn)).status_code == 403
    assert not Nota.objects.exists()


def test_metodos_nao_permitidos(pn):
    c = api(pn.u.prof_a1)
    for nome in ("prof_notas", "prof_lancamento"):
        for metodo in (c.post, c.delete, c.patch):
            assert (
                metodo(url(nome, pn.g_mat.pk), "{}", content_type="application/json").status_code
                == 405
            )
    assert (
        c.put(
            url("prof_lancamento", pn.g_mat.pk), "{}", content_type="application/json"
        ).status_code
        == 405
    )


def test_modo_lista_so_periodos_do_ano_da_turma(pn):
    from apps.estrutura_academica.services import configurar_periodos

    configurar_periodos(pn.u.admin_a, pn.ano_prox.pk, "bimestral")
    ids = {
        p["id"]
        for p in api(pn.u.prof_a1).get(url("prof_lancamento", pn.g_mat.pk)).json()["periodos"]
    }
    assert pn.p1.pk in ids and len(ids) == 2  # os 2 trimestres de 2026; nada de 2027


def test_periodo_reaberto_volta_a_aparecer_como_aberto(pn):
    from apps.avaliacao.fechamento import reabrir_periodo

    fechar_periodo(pn.u.gestor_a1, pn.t_a1.pk, pn.p1.pk, permitir_pendencias=True)
    reabrir_periodo(pn.u.gestor_a1, pn.t_a1.pk, pn.p1.pk, "correção de nota esquecida")
    periodos = api(pn.u.prof_a1).get(url("prof_lancamento", pn.g_mat.pk)).json()["periodos"]
    assert {p["id"]: p["fechado"] for p in periodos}[pn.p1.pk] is False


def test_leitura_de_notas_nao_mistura_disciplinas(pn):
    from apps.avaliacao.services import lancar_nota

    pn.g_por.professor = pn.u.prof_a1
    pn.g_por.save()
    lancar_nota(pn.u.prof_a1, pn.g_por.pk, pn.m_joao.pk, pn.p1.pk, 9)
    lido = api(pn.u.prof_a1).get(url("prof_notas", pn.g_mat.pk) + f"?periodo={pn.p1.pk}").json()
    assert lido["notas"] == []
