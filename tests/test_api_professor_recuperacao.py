"""API do professor: recuperação e conselho (mesmas travas do portal)."""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.fechamento import fechar_ano, fechar_periodo
from apps.avaliacao.models import DecisaoConselho, NotaRecuperacao
from apps.avaliacao.services import lancar_nota
from apps.frequencia.services import registrar_frequencia
from apps.matriculas.services import encerrar_matricula
from tests.helpers import logar, token_para
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pr(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_joao.pk, x.p1.pk, 3)
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_joao.pk, x.p2.pk, 4)  # média 3,5: abaixo
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_maria.pk, x.p1.pk, 9)  # aprovada por nota
    return x


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="professor"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def enviar(c, metodo, caminho, corpo):
    return getattr(c, metodo)(caminho, json.dumps(corpo), content_type="application/json")


def rec(pr, c=None, **valores):
    c = c or api(pr.u.prof_a1)
    notas = [{"matricula": m, "valor": v} for m, v in valores.items()]
    return enviar(c, "put", url("prof_recuperacao", pr.g_mat.pk), {"notas": notas})


def conselho(pr, c=None, matricula=None, justificativa="Evolução no ano"):
    c = c or api(pr.u.gestor_a1)
    return enviar(
        c,
        "post",
        url("prof_conselho", pr.g_mat.pk),
        {"matricula": (matricula or pr.m_joao).pk, "justificativa": justificativa},
    )


def linha(r, matricula):
    return next(x for x in r.json()["resultados"] if x["matricula"] == matricula.pk)


# --- leitura -------------------------------------------------------------------------------------


def test_lista_media_resultado_e_recuperacao(pr):
    r = api(pr.u.prof_a1).get(url("prof_recuperacao", pr.g_mat.pk))
    assert r.status_code == 200 and "no-store" in r["Cache-Control"]
    j = linha(r, pr.m_joao)
    assert j["media_final"] == "3.50" and j["resultado"] == "abaixo_da_media"
    assert j["recuperacao"] is None and j["estudante"] == pr.m_joao.estudante.nome_completo
    m = linha(r, pr.m_maria)
    assert m["resultado"] == "aprovado" and m["pode_decidir_conselho"] is False


def test_pode_decidir_conselho_so_para_gestao(pr):
    r = api(pr.u.prof_a1).get(url("prof_recuperacao", pr.g_mat.pk))
    assert linha(r, pr.m_joao)["pode_decidir_conselho"] is False
    r = api(pr.u.gestor_a1).get(url("prof_recuperacao", pr.g_mat.pk))
    assert linha(r, pr.m_joao)["pode_decidir_conselho"] is True
    assert linha(r, pr.m_maria)["pode_decidir_conselho"] is False


def test_reprovado_por_faltas_tambem_pode_ir_ao_conselho(pr):
    pr.g_mat.carga_horaria_anual = 8
    pr.g_mat.save()
    lancar_nota(pr.u.prof_a1, pr.g_mat.pk, pr.m_maria.pk, pr.p2.pk, 9)
    for dia in (2, 3):
        registrar_frequencia(
            pr.u.prof_a1, pr.g_mat.pk, date(2026, 3, dia), {pr.m_maria.pk: "falta"}
        )
    r = api(pr.u.gestor_a1).get(url("prof_recuperacao", pr.g_mat.pk))
    m = linha(r, pr.m_maria)
    assert m["resultado"] == "reprovado_faltas" and m["pode_decidir_conselho"] is True


def test_so_matriculas_ativas_aparecem(pr):
    encerrar_matricula(pr.u.gestor_a1, pr.m_maria.pk, "transferida", "Mudou de cidade")
    r = api(pr.u.prof_a1).get(url("prof_recuperacao", pr.g_mat.pk))
    assert [x["matricula"] for x in r.json()["resultados"]] == [pr.m_joao.pk]


# --- recuperação ---------------------------------------------------------------------------------


def test_lanca_corrige_e_recalcula(pr):
    r = rec(pr, **{str(pr.m_joao.pk): "7.5"})
    assert r.status_code == 200
    j = linha(r, pr.m_joao)
    assert j["recuperacao"] == "7.50" and j["resultado"] == "aprovado_recuperacao"
    assert NotaRecuperacao.objects.get(matricula=pr.m_joao).valor == Decimal("7.50")
    assert RegistroAuditoria.objects.filter(acao="recuperacao.lancada").count() == 1
    r = rec(pr, **{str(pr.m_joao.pk): "2"})
    assert linha(r, pr.m_joao)["recuperacao"] == "2.00"
    assert NotaRecuperacao.objects.count() == 1


@pytest.mark.parametrize(
    "valor", ["11", "-1", "abc", None, ""],
)  # fmt: skip
def test_valor_invalido(pr, valor):
    r = rec(pr, **{str(pr.m_joao.pk): valor})
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
    assert not NotaRecuperacao.objects.exists()


@pytest.mark.parametrize(
    "notas",
    [[], [{"matricula": 1, "valor": "5"}, {"matricula": 1, "valor": "6"}], [{"valor": "5"}]],
)
def test_lote_invalido(pr, notas):
    r = enviar(api(pr.u.prof_a1), "put", url("prof_recuperacao", pr.g_mat.pk), {"notas": notas})
    assert r.status_code == 400 and not NotaRecuperacao.objects.exists()


def test_lote_e_tudo_ou_nada(pr):
    r = rec(pr, **{str(pr.m_joao.pk): "8", str(pr.m_maria.pk + 9999): "5"})
    assert r.status_code == 400 and "não pertence" in str(r.json()["detalhes"])
    assert not NotaRecuperacao.objects.exists()


def test_ano_fechado_bloqueia_recuperacao_e_conselho(pr):
    g = pr.u.gestor_a1
    lancar_nota(g, pr.g_mat.pk, pr.m_maria.pk, pr.p2.pk, 9)
    for m in (pr.m_joao, pr.m_maria):
        for p in (pr.p1, pr.p2):
            lancar_nota(g, pr.g_por.pk, m.pk, p.pk, 6)
    for p in (pr.p1, pr.p2):
        fechar_periodo(g, pr.t_a1.pk, p.pk)
    fechar_ano(g, pr.t_a1.pk)
    r = rec(pr, c=api(g), **{str(pr.m_joao.pk): "7"})
    assert r.status_code == 400 and not NotaRecuperacao.objects.exists()
    r = conselho(pr)
    assert r.status_code == 400 and not DecisaoConselho.objects.exists()


# --- conselho ------------------------------------------------------------------------------------


def test_conselho_so_gestao(pr):
    r = conselho(pr, c=api(pr.u.prof_a1))
    assert r.status_code == 403 and not DecisaoConselho.objects.exists()
    r = conselho(pr)
    assert r.status_code == 200 and DecisaoConselho.objects.count() == 1
    assert linha(r, pr.m_joao)["resultado"] == "aprovado_conselho"
    assert RegistroAuditoria.objects.filter(acao="conselho.aprovacao").count() == 1
    r = conselho(pr)  # segunda decisão
    assert r.status_code == 400 and "já decidiu" in str(r.json()["detalhes"])
    assert DecisaoConselho.objects.count() == 1


def test_conselho_justificativa_e_alvo(pr):
    r = conselho(pr, justificativa="curta")
    assert r.status_code == 400 and not DecisaoConselho.objects.exists()
    r = conselho(pr, justificativa="x" * 501)
    assert r.status_code == 400 and not DecisaoConselho.objects.exists()
    r = conselho(pr, matricula=pr.m_maria)  # aprovada por nota
    assert r.status_code == 400 and "sem aprovação por nota" in str(r.json()["detalhes"])
    r = enviar(
        api(pr.u.gestor_a1),
        "post",
        url("prof_conselho", pr.g_mat.pk),
        {"matricula": "lixo", "justificativa": "Justificativa ok."},
    )
    assert r.status_code == 400
    r = enviar(
        api(pr.u.gestor_a1),
        "post",
        url("prof_conselho", pr.g_mat.pk),
        {"matricula": 999999, "justificativa": "Justificativa ok."},
    )
    assert r.status_code == 400
    assert not DecisaoConselho.objects.exists()


# --- segurança -----------------------------------------------------------------------------------


def chamadas(pr):
    g = pr.g_mat.pk
    return [
        ("get", url("prof_recuperacao", g), None),
        (
            "put",
            url("prof_recuperacao", g),
            {"notas": [{"matricula": pr.m_joao.pk, "valor": "9"}]},
        ),
        (
            "post",
            url("prof_conselho", g),
            {"matricula": pr.m_joao.pk, "justificativa": "Justificativa ok."},
        ),
    ]


def chamar(c, metodo, caminho, corpo):
    if corpo is None:
        return getattr(c, metodo)(caminho)
    return enviar(c, metodo, caminho, corpo)


def test_idor_outro_professor_e_outras_escolas(pr):
    for quem in (pr.prof2, pr.u.gestor_b1, pr.gestor_a2):
        for metodo, caminho, corpo in chamadas(pr):
            r = chamar(api(quem), metodo, caminho, corpo)
            assert r.status_code in (403, 404), (quem, metodo, r.status_code)
    assert not NotaRecuperacao.objects.exists() and not DecisaoConselho.objects.exists()
    inexistente = url("prof_recuperacao", 999999)
    assert api(pr.u.prof_a1).get(inexistente).status_code == 404


def test_sem_credencial_e_escopo_errado(pr):
    for metodo, caminho, corpo in chamadas(pr):
        assert chamar(Client(), metodo, caminho, corpo).status_code in (401, 403)
        for escopo in ("perfil", "responsavel"):
            r = chamar(api(pr.u.gestor_a1, escopo), metodo, caminho, corpo)
            assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    assert not NotaRecuperacao.objects.exists() and not DecisaoConselho.objects.exists()


def test_sessao_exige_csrf_e_metodos(pr):
    c = Client(enforce_csrf_checks=True)
    logar(c, pr.u.gestor_a1)
    for metodo, caminho, corpo in chamadas(pr)[1:]:
        assert chamar(c, metodo, caminho, corpo).status_code == 403
    assert not NotaRecuperacao.objects.exists() and not DecisaoConselho.objects.exists()
    c2 = api(pr.u.gestor_a1)
    assert enviar(c2, "post", url("prof_recuperacao", pr.g_mat.pk), {}).status_code == 405
    assert c2.get(url("prof_conselho", pr.g_mat.pk)).status_code == 405
