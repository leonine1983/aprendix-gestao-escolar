"""API do professor: calendário da disciplina e pendências de notas."""

from datetime import date
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.services import lancar_nota
from apps.estrutura_academica.models import EventoCalendario, TipoEvento
from tests.helpers import logar, token_para
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

HOJE = date(2026, 3, 10)  # só o 1º trimestre já começou


@pytest.fixture
def pc(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


@pytest.fixture
def hoje(monkeypatch):
    monkeypatch.setattr("apps.api.v1.professor.timezone", SimpleNamespace(localdate=lambda: HOJE))


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="professor"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def evento(pc, escola, dia, tipo=TipoEvento.FERIADO, descricao="Feriado"):
    return EventoCalendario.objects.create(
        rede=pc.rede_a, escola=escola, data=dia, tipo=tipo, descricao=descricao
    )


def cal(pc, c=None, grade=None, **q):
    c = c or api(pc.u.prof_a1)
    q.setdefault("de", "2026-01-01")
    q.setdefault("ate", "2026-12-31")
    return c.get(url("prof_calendario", (grade or pc.g_mat).pk), q)


# --- calendário ----------------------------------------------------------------------------------


def test_calendario_mostra_eventos_da_rede_e_da_escola_e_periodos(pc):
    evento(pc, None, date(2026, 4, 21), descricao="Tiradentes")
    evento(pc, pc.a1, date(2026, 5, 2), TipoEvento.SABADO_LETIVO, "Reposição")
    r = cal(pc)
    assert r.status_code == 200 and "no-store" in r["Cache-Control"]
    b = r.json()
    assert [(e["data"], e["tipo"], e["escopo"]) for e in b["eventos"]] == [
        ("2026-04-21", "feriado", "rede"),
        ("2026-05-02", "sabado_letivo", "escola"),
    ]
    assert [p["nome"] for p in b["periodos"]] == ["1º tri", "2º tri"]
    assert b["periodos"][0]["inicio"] == "2026-02-01" and b["de"] == "2026-01-01"


def test_calendario_nao_mostra_evento_de_outra_escola_nem_fora_do_intervalo(pc):
    evento(pc, pc.a2, date(2026, 4, 21), descricao="Só da escola A2")
    evento(pc, None, date(2027, 1, 5), descricao="Fora do intervalo")
    assert cal(pc).json()["eventos"] == []
    assert cal(pc, de="2027-01-05", ate="2027-01-05").json()["eventos"][0]["data"] == "2027-01-05"


def test_calendario_nao_mostra_evento_de_outra_rede(pc):
    EventoCalendario.objects.create(
        rede=pc.rede_b, escola=None, data=date(2026, 4, 21), tipo=TipoEvento.FERIADO, descricao="B"
    )
    assert cal(pc).json()["eventos"] == []


@pytest.mark.parametrize(
    "q",
    [
        {"de": "", "ate": "2026-12-31"},
        {"de": "lixo", "ate": "2026-12-31"},
        {"de": "2026-02-30", "ate": "2026-12-31"},
        {"de": "2026-12-31", "ate": "2026-01-01"},
        {"de": "2025-01-01", "ate": "2026-12-31"},  # mais de 400 dias
    ],
)
def test_intervalo_invalido(pc, q):
    r = api(pc.u.prof_a1).get(url("prof_calendario", pc.g_mat.pk), q)
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"


def test_calendario_sem_parametros(pc):
    assert api(pc.u.prof_a1).get(url("prof_calendario", pc.g_mat.pk)).status_code == 400


def test_calendario_acesso_e_escopo(pc):
    alvo = url("prof_calendario", pc.g_mat.pk)
    q = {"de": "2026-01-01", "ate": "2026-12-31"}
    for quem in (pc.prof2, pc.u.gestor_b1, pc.gestor_a2):
        assert api(quem).get(alvo, q).status_code in (403, 404)
    assert api(pc.u.prof_a1).get(url("prof_calendario", 999999), q).status_code == 404
    assert Client().get(alvo, q).status_code in (401, 403)
    for escopo in ("perfil", "responsavel"):
        r = api(pc.u.prof_a1, escopo).get(alvo, q)
        assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    assert api(pc.u.gestor_a1).get(alvo, q).status_code == 200
    assert api(pc.u.prof_a1).post(alvo, "{}", content_type="application/json").status_code == 405


# --- pendências ----------------------------------------------------------------------------------


def pendencias(c):
    return c.get(url("prof_pendencias")).json()


def da_disciplina(lista, grade):
    return [p for p in lista if p["disciplina"] == grade.pk]


def test_pendencias_contam_estudantes_sem_nota_do_periodo_iniciado(pc, hoje):
    r = api(pc.u.prof_a1).get(url("prof_pendencias"))
    assert r.status_code == 200 and "no-store" in r["Cache-Control"]
    p = da_disciplina(r.json(), pc.g_mat)
    assert len(p) == 1  # só o 1º trimestre começou
    assert p[0]["periodo"] == pc.p1.pk and p[0]["notas_pendentes"] == 2
    assert p[0]["disciplina_nome"] == pc.g_mat.disciplina.nome and p[0]["turma_nome"]
    lancar_nota(pc.u.prof_a1, pc.g_mat.pk, pc.m_joao.pk, pc.p1.pk, 7)
    assert da_disciplina(pendencias(api(pc.u.prof_a1)), pc.g_mat)[0]["notas_pendentes"] == 1
    lancar_nota(pc.u.prof_a1, pc.g_mat.pk, pc.m_maria.pk, pc.p1.pk, 8)
    assert da_disciplina(pendencias(api(pc.u.prof_a1)), pc.g_mat) == []


def test_periodo_fechado_nao_gera_pendencia_e_futuro_tambem(pc, hoje):
    fechar_periodo(pc.u.gestor_a1, pc.t_a1.pk, pc.p1.pk, permitir_pendencias=True)
    assert da_disciplina(pendencias(api(pc.u.prof_a1)), pc.g_mat) == []


def test_pendencias_so_das_minhas_disciplinas(pc, hoje):
    meus = {p["disciplina"] for p in pendencias(api(pc.u.prof_a1))}
    dela = {p["disciplina"] for p in pendencias(api(pc.prof2))}
    assert pc.g_mat.pk in meus and pc.g_mat.pk not in dela
    assert pendencias(api(pc.u.gestor_b1)) == []  # sem disciplina atribuída
    assert pendencias(api(pc.gestor_a2)) == []


def test_pendencias_so_estudantes_ativos(pc, hoje):
    from apps.matriculas.services import encerrar_matricula

    encerrar_matricula(pc.u.gestor_a1, pc.m_maria.pk, "transferida", "Mudou de cidade")
    assert da_disciplina(pendencias(api(pc.u.prof_a1)), pc.g_mat)[0]["notas_pendentes"] == 1


def test_pendencias_escopo_e_metodos(pc, hoje):
    alvo = url("prof_pendencias")
    assert Client().get(alvo).status_code in (401, 403)
    for escopo in ("perfil", "responsavel"):
        r = api(pc.u.prof_a1, escopo).get(alvo)
        assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    r = api(pc.u.prof_a1).post(alvo, "{}", content_type="application/json")
    assert r.status_code == 405
    c = Client()
    logar(c, pc.u.prof_a1)
    assert c.get(alvo).status_code == 200
