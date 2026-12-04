"""API do responsável: frequência e calendário dos filhos vigentes (só leitura)."""

from datetime import date, timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from apps.estrutura_academica.models import EventoCalendario, TipoEvento
from apps.frequencia.services import registrar_frequencia
from apps.identidade.models import Usuario
from apps.responsaveis.models import VinculoResponsavel
from apps.responsaveis.services import associar_conta, vincular_responsavel
from tests.helpers import logar, token_para
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_boletim import bo  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

D1, D2, D3 = date(2026, 3, 2), date(2026, 3, 3), date(2026, 3, 4)


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="responsavel"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


@pytest.fixture
def fr(bo):  # noqa: F811
    for dia, joao, maria in ((D1, "presente", "falta"), (D2, "falta", "presente")):
        registrar_frequencia(
            bo.u.prof_a1, bo.g_mat.pk, dia, {bo.m_joao.pk: joao, bo.m_maria.pk: maria}
        )
    registrar_frequencia(bo.u.prof_a1, bo.g_por.pk, D3, {bo.m_joao.pk: "justificada"})
    return bo


# --- frequência ----------------------------------------------------------------------------------


def test_lista_so_do_filho_mais_recente_primeiro(fr):
    r = api(fr.mae).get(url("resp_frequencia", fr.m_joao.pk))
    assert r.status_code == 200 and "no-store" in r["Cache-Control"]
    b = r.json()
    assert b["total"] == 3
    assert [(x["data"], x["situacao"]) for x in b["resultados"]] == [
        ("2026-03-04", "justificada"),
        ("2026-03-03", "falta"),
        ("2026-03-02", "presente"),
    ]
    assert set(b["resultados"][0]) == {"data", "aula", "disciplina", "situacao"}
    assert b["resultados"][0]["disciplina"] == fr.g_por.disciplina.nome
    assert b["resultados"][0]["aula"] == 1


def test_filtra_por_intervalo(fr):
    c = api(fr.mae)
    r = c.get(url("resp_frequencia", fr.m_joao.pk), {"de": "2026-03-03", "ate": "2026-03-03"})
    assert [x["data"] for x in r.json()["resultados"]] == ["2026-03-03"]
    r = c.get(url("resp_frequencia", fr.m_joao.pk), {"de": "2026-03-04"})
    assert r.json()["total"] == 1
    r = c.get(url("resp_frequencia", fr.m_joao.pk), {"ate": "2026-03-02"})
    assert r.json()["total"] == 1


@pytest.mark.parametrize(
    "q", [{"de": "lixo"}, {"ate": "2026-02-30"}, {"de": "2026-03-05", "ate": "2026-03-01"},
          {"de": "2024-01-01", "ate": "2026-12-31"}],
)  # fmt: skip
def test_intervalo_invalido(fr, q):
    r = api(fr.mae).get(url("resp_frequencia", fr.m_joao.pk), q)
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"


def test_paginacao(fr):
    r = api(fr.mae).get(url("resp_frequencia", fr.m_joao.pk), {"tamanho": 2})
    b = r.json()
    assert len(b["resultados"]) == 2 and b["total"] == 3 and b["proxima"]
    assert api(fr.mae).get(url("resp_frequencia", fr.m_joao.pk), {"tamanho": 101}).status_code in (
        200,
        400,
    )


def test_nao_vaza_frequencia_de_outro_estudante_nem_de_nao_responsavel(fr):
    for alvo in (fr.m_maria.pk, 999999):
        assert api(fr.mae).get(url("resp_frequencia", alvo)).status_code == 404
    outra = Usuario.objects.create_user(email="outra.mae@exemplo.invalid")
    v = vincular_responsavel(fr.sec_a1, fr.m_maria.estudante_id, "Outra Mãe", "mae")
    associar_conta(fr.u.gestor_a1, v.responsavel_id, outra.pk)
    assert api(outra).get(url("resp_frequencia", fr.m_joao.pk)).status_code == 404
    ok = api(outra).get(url("resp_frequencia", fr.m_maria.pk)).json()
    assert [x["situacao"] for x in ok["resultados"]] == ["presente", "falta"]
    for quem in (fr.u.prof_a1, fr.u.gestor_a1, fr.u.admin_a, fr.u.gestor_b1):
        assert api(quem).get(url("resp_frequencia", fr.m_joao.pk)).status_code == 404


def test_vinculo_encerrado_tira_o_acesso(fr):
    ontem = timezone.localdate() - timedelta(days=1)
    VinculoResponsavel.objects.update(inicio=ontem - timedelta(days=30), fim=ontem)
    assert api(fr.mae).get(url("resp_frequencia", fr.m_joao.pk)).status_code == 404
    assert api(fr.mae).get(url("resp_calendario", fr.m_joao.pk), CAL).status_code == 404


def test_leitura_e_auditada_sem_dados_do_estudante(fr):
    api(fr.mae).get(url("resp_frequencia", fr.m_joao.pk))
    r = RegistroAuditoria.objects.get(acao="frequencia.consultada")
    assert r.entidade_id == str(fr.m_joao.pk) or r.entidade_id == fr.m_joao.pk
    assert r.contexto == {"perfil": "responsavel", "estudante_id": fr.m_joao.estudante_id}
    assert "falta" not in str(r.contexto) and fr.joao.nome_completo not in str(r.contexto)
    api(fr.mae).get(url("resp_frequencia", fr.m_maria.pk))  # 404 não audita
    assert RegistroAuditoria.objects.filter(acao="frequencia.consultada").count() == 1


def test_conta_inativa_e_somente_leitura_e_escopo(fr):
    alvo = url("resp_frequencia", fr.m_joao.pk)
    assert Client().get(alvo).status_code in (401, 403)
    for escopo in ("perfil", "professor"):
        r = api(fr.mae, escopo).get(alvo)
        assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    for metodo in ("post", "put", "patch", "delete"):
        r = getattr(api(fr.mae), metodo)(alvo, "{}", content_type="application/json")
        assert r.status_code == 405
    c = Client()
    logar(c, fr.mae)
    assert c.get(alvo).status_code == 200
    fr.mae.is_active = False
    fr.mae.save()
    assert api(fr.mae).get(alvo).status_code == 401


# --- calendário ----------------------------------------------------------------------------------

CAL = {"de": "2026-01-01", "ate": "2026-12-31"}


def test_calendario_da_escola_do_filho(fr):
    EventoCalendario.objects.create(
        rede=fr.rede_a, escola=None, data=date(2026, 4, 21), tipo=TipoEvento.FERIADO, descricao="R"
    )
    EventoCalendario.objects.create(
        rede=fr.rede_a, escola=fr.a1, data=date(2026, 5, 2), tipo=TipoEvento.RECESSO, descricao="E"
    )
    EventoCalendario.objects.create(
        rede=fr.rede_a, escola=fr.a2, data=date(2026, 6, 1), tipo=TipoEvento.RECESSO, descricao="X"
    )
    EventoCalendario.objects.create(
        rede=fr.rede_b, escola=None, data=date(2026, 7, 1), tipo=TipoEvento.FERIADO, descricao="Y"
    )
    r = api(fr.mae).get(url("resp_calendario", fr.m_joao.pk), CAL)
    assert r.status_code == 200 and "no-store" in r["Cache-Control"]
    b = r.json()
    assert [(e["data"], e["escopo"]) for e in b["eventos"]] == [
        ("2026-04-21", "rede"),
        ("2026-05-02", "escola"),
    ]
    assert [p["nome"] for p in b["periodos"]] == ["1º tri", "2º tri"]


@pytest.mark.parametrize(
    "q",
    [{}, {"de": "2026-01-01"}, {"de": "lixo", "ate": "2026-02-01"},
     {"de": "2026-02-01", "ate": "2026-01-01"}, {"de": "2024-01-01", "ate": "2026-12-31"}],
)  # fmt: skip
def test_calendario_intervalo_invalido(fr, q):
    assert api(fr.mae).get(url("resp_calendario", fr.m_joao.pk), q).status_code == 400


def test_calendario_idor_e_escopo(fr):
    assert api(fr.mae).get(url("resp_calendario", fr.m_maria.pk), CAL).status_code == 404
    assert api(fr.mae).get(url("resp_calendario", 999999), CAL).status_code == 404
    assert api(fr.u.prof_a1).get(url("resp_calendario", fr.m_joao.pk), CAL).status_code == 404
    assert Client().get(url("resp_calendario", fr.m_joao.pk), CAL).status_code in (401, 403)
    r = api(fr.mae, "professor").get(url("resp_calendario", fr.m_joao.pk), CAL)
    assert r.status_code == 403
    r = api(fr.mae).post(
        url("resp_calendario", fr.m_joao.pk), "{}", content_type="application/json"
    )
    assert r.status_code == 405
