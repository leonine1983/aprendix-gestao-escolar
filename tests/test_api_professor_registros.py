"""API do professor: parecer, desenvolvimento, conceitos e habilidades (mesmas travas do portal)."""

import json
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import atualizar_configuracao
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import ConceitoLancado, ParecerDescritivo, RegistroDesenvolvimento
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from tests.helpers import logar, token_para
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import CAMPO, TXT, conceitos, modelo_parecer

pytestmark = pytest.mark.django_db


@pytest.fixture
def pp(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    modelo_parecer(x)
    return x


@pytest.fixture
def pc(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.modelo, x.niv = conceitos(x)
    return x


@pytest.fixture
def ph(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.modelo, x.niv = conceitos(x, "habilidades")
    return x


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="professor"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def enviar(c, metodo, caminho, corpo):
    return getattr(c, metodo)(caminho, json.dumps(corpo), content_type="application/json")


# --- parecer -------------------------------------------------------------------------------------


def put_parecer(pp, c=None, matricula=None, **corpo):
    c = c or api(pp.u.prof_a1)
    corpo.setdefault("periodo", pp.p1.pk)
    return enviar(c, "put", url("prof_parecer", (matricula or pp.m_joao).pk), corpo)


def test_registra_e_le_parecer_e_desenvolvimento(pp):
    r = put_parecer(pp, parecer=TXT, desenvolvimento={CAMPO: "Brinca com os colegas."})
    assert r.status_code == 200
    b = r.json()
    assert b["parecer"] == TXT and b["matricula"] == pp.m_joao.pk and b["periodo"] == pp.p1.pk
    assert b["desenvolvimento"] == [{"campo": CAMPO, "texto": "Brinca com os colegas."}]
    g = api(pp.u.prof_a1).get(url("prof_parecer", pp.m_joao.pk), {"periodo": pp.p1.pk})
    assert g.status_code == 200 and g.json() == b and "no-store" in g["Cache-Control"]
    assert ParecerDescritivo.objects.count() == 1 and RegistroDesenvolvimento.objects.count() == 1


def test_auditoria_nao_guarda_texto(pp):
    put_parecer(pp, parecer=TXT, desenvolvimento={CAMPO: "Segredo do desenvolvimento."})
    registros = RegistroAuditoria.objects.filter(acao__in=("parecer.registrado",))
    assert registros.count() == 1
    todo = json.dumps(list(RegistroAuditoria.objects.values()), default=str)
    assert TXT not in todo and "Segredo do desenvolvimento" not in todo


def test_campo_omitido_nao_muda_e_vazio_e_recusado(pp):
    put_parecer(pp, parecer=TXT, desenvolvimento={CAMPO: "Brinca."})
    r = put_parecer(pp, desenvolvimento={CAMPO: "Novo texto."})
    assert r.json()["parecer"] == TXT and r.json()["desenvolvimento"][0]["texto"] == "Novo texto."
    for invalido in ({"parecer": ""}, {"parecer": "   "}, {"desenvolvimento": {CAMPO: ""}}):
        r = put_parecer(pp, **invalido)
        assert r.status_code == 400
    assert ParecerDescritivo.objects.get().texto == TXT


@pytest.mark.parametrize(
    "corpo",
    [
        {},
        {"parecer": "x" * 4001},
        {"desenvolvimento": {CAMPO: "x" * 2001}},
        {"desenvolvimento": {"inventado": "texto"}},
        {"desenvolvimento": {}},
        {"desenvolvimento": ["x"]},
        {"parecer": 123},
    ],
)
def test_entradas_invalidas(pp, corpo):
    r = put_parecer(pp, **corpo)
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
    assert not ParecerDescritivo.objects.exists()
    assert not RegistroDesenvolvimento.objects.exists()


def test_tudo_ou_nada_entre_parecer_e_desenvolvimento(pp):
    fechar_periodo(pp.u.gestor_a1, pp.t_a1.pk, pp.p2.pk, permitir_pendencias=True)
    r = put_parecer(pp, periodo=pp.p2.pk, parecer=TXT, desenvolvimento={CAMPO: "x"})
    assert r.status_code == 400 and "fechado" in str(r.json()["detalhes"])
    assert not ParecerDescritivo.objects.exists()


def test_desenvolvimento_recusado_desfaz_o_parecer_ja_gravado(pp):
    r = put_parecer(pp, parecer=TXT, desenvolvimento={CAMPO: "\u200b"})  # só caractere invisível
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
    assert not ParecerDescritivo.objects.exists()
    assert not RegistroDesenvolvimento.objects.exists()


def test_periodo_invalido_ou_de_outro_ano(pp):
    for periodo in ("lixo", 999999, pp.p_outro_ano.pk):
        r = put_parecer(pp, periodo=periodo, parecer=TXT)
        assert r.status_code == 400
        g = api(pp.u.prof_a1).get(url("prof_parecer", pp.m_joao.pk), {"periodo": periodo})
        assert g.status_code == 400
    assert api(pp.u.prof_a1).get(url("prof_parecer", pp.m_joao.pk)).status_code == 400
    assert not ParecerDescritivo.objects.exists()


def test_turma_sem_parecer_recusa(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    r = put_parecer(x, parecer=TXT)
    assert r.status_code == 400 and "não usa parecer" in str(r.json()["detalhes"])


def test_texto_html_sai_como_dado(pp):
    put_parecer(pp, parecer="</textarea><script>alert(1)</script>")
    g = api(pp.u.prof_a1).get(url("prof_parecer", pp.m_joao.pk), {"periodo": pp.p1.pk})
    assert g["Content-Type"].startswith("application/json")
    assert g.json()["parecer"] == "</textarea><script>alert(1)</script>"


def test_parecer_sem_registro_volta_nulo(pp):
    g = api(pp.u.prof_a1).get(url("prof_parecer", pp.m_joao.pk), {"periodo": pp.p1.pk})
    assert g.json()["parecer"] is None and g.json()["desenvolvimento"] == []


def test_coordenador_so_escreve_com_a_chave(pp):
    coord = Usuario.objects.create_user(email="coord.api@exemplo.invalid")
    Vinculo.objects.create(usuario=coord, papel=Papel.COORDENADOR, rede=pp.rede_a, escola=pp.a1)
    assert put_parecer(pp, c=api(coord), parecer=TXT).status_code == 403
    assert not ParecerDescritivo.objects.exists()
    atualizar_configuracao(pp.u.admin_a, pp.rede_a.pk, coordenador_pode_lancar=True)
    assert put_parecer(pp, c=api(coord), parecer=TXT).status_code == 200
    assert ParecerDescritivo.objects.count() == 1
    # escrever não dá direito de ler: a leitura segue só para administração e professor da turma
    g = api(coord).get(url("prof_parecer", pp.m_joao.pk), {"periodo": pp.p1.pk})
    assert g.status_code == 404


def test_parecer_idor_escopo_e_csrf(pp):
    put_parecer(pp, parecer=TXT)
    alvo = url("prof_parecer", pp.m_joao.pk)
    for quem in (pp.prof2, pp.u.gestor_b1, pp.gestor_a2):
        c = api(quem)
        assert c.get(alvo, {"periodo": pp.p1.pk}).status_code in (403, 404)
        assert put_parecer(pp, c=c, parecer="invasão").status_code in (403, 404)
    assert ParecerDescritivo.objects.get().texto == TXT
    assert api(pp.u.prof_a1).get(url("prof_parecer", 999999), {"periodo": 1}).status_code == 404
    assert Client().get(alvo).status_code in (401, 403)
    for escopo in ("perfil", "responsavel"):
        r = api(pp.u.prof_a1, escopo).get(alvo, {"periodo": pp.p1.pk})
        assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    c = Client(enforce_csrf_checks=True)
    logar(c, pp.u.prof_a1)
    assert enviar(c, "put", alvo, {"periodo": pp.p1.pk, "parecer": "csrf"}).status_code == 403
    assert ParecerDescritivo.objects.get().texto == TXT
    assert enviar(api(pp.u.prof_a1), "post", alvo, {}).status_code == 405


# --- conceitos -----------------------------------------------------------------------------------


def put_conceitos(x, c=None, grade=None, **corpo):
    c = c or api(x.u.prof_a1)
    corpo.setdefault("periodo", x.p1.pk)
    return enviar(c, "put", url("prof_conceitos", (grade or x.g_mat).pk), corpo)


def lote(pc, joao="D", maria="E"):
    return [
        {"matricula": pc.m_joao.pk, "nivel": pc.niv[joao].pk},
        {"matricula": pc.m_maria.pk, "nivel": pc.niv[maria].pk},
    ]


def test_conceitos_lanca_corrige_e_le(pc):
    r = put_conceitos(pc, conceitos=lote(pc))
    assert r.status_code == 200
    b = r.json()
    assert b["modalidade"] == "conceito" and b["descritor"] == ""
    assert [n["sigla"] for n in b["niveis"]] == ["D", "E", "N"]
    assert {c["matricula"]: c["nivel"] for c in b["conceitos"]} == {
        pc.m_joao.pk: pc.niv["D"].pk,
        pc.m_maria.pk: pc.niv["E"].pk,
    }
    r = put_conceitos(pc, conceitos=lote(pc, joao="N"))
    assert ConceitoLancado.objects.get(matricula=pc.m_joao).nivel.sigla == "N"
    assert ConceitoLancado.objects.count() == 2
    g = api(pc.u.prof_a1).get(url("prof_conceitos", pc.g_mat.pk), {"periodo": pc.p1.pk})
    assert g.status_code == 200 and g.json() == r.json()
    assert RegistroAuditoria.objects.filter(acao="conceito.lancado").count() == 3


def test_conceitos_nivel_de_outra_escala_e_tudo_ou_nada(pc):
    corpo = [
        {"matricula": pc.m_joao.pk, "nivel": pc.niv["D"].pk},
        {"matricula": pc.m_maria.pk, "nivel": 999999},
    ]
    r = put_conceitos(pc, conceitos=corpo)
    assert r.status_code == 400 and "Nível inválido" in str(r.json()["detalhes"])
    assert not ConceitoLancado.objects.exists()


@pytest.mark.parametrize(
    "conceitos_",
    [
        [],
        [{"matricula": 1, "nivel": 1}, {"matricula": 1, "nivel": 2}],
        [{"matricula": 1}],
        [{"matricula": "x", "nivel": 1}],
        [{"matricula": 0, "nivel": 1}],
    ],
)
def test_conceitos_lote_invalido(pc, conceitos_):
    r = put_conceitos(pc, conceitos=conceitos_)
    assert r.status_code == 400 and not ConceitoLancado.objects.exists()


def test_conceito_nao_aceita_habilidade_e_matricula_de_fora(pc):
    r = put_conceitos(pc, conceitos=lote(pc), descritor="Ler")
    assert r.status_code == 400 and not ConceitoLancado.objects.exists()
    r = put_conceitos(pc, conceitos=[{"matricula": pc.m_joao.pk + 9999, "nivel": pc.niv["D"].pk}])
    assert r.status_code in (400, 404) and not ConceitoLancado.objects.exists()


def test_disciplina_sem_modelo_de_conceito(pc):
    r = put_conceitos(pc, grade=pc.g_por, c=api(pc.u.gestor_a1), conceitos=lote(pc))
    assert r.status_code == 400 and "não usa conceitos" in str(r.json()["detalhes"])
    g = api(pc.u.gestor_a1).get(url("prof_conceitos", pc.g_por.pk), {"periodo": pc.p1.pk})
    assert g.status_code == 400


def test_conceitos_periodo_fechado_e_invalido(pc):
    fechar_periodo(pc.u.gestor_a1, pc.t_a1.pk, pc.p1.pk, permitir_pendencias=True)
    r = put_conceitos(pc, conceitos=lote(pc))
    assert r.status_code == 400 and "fechado" in str(r.json()["detalhes"])
    for periodo in ("lixo", 999999):
        assert put_conceitos(pc, periodo=periodo, conceitos=lote(pc)).status_code == 400
        g = api(pc.u.prof_a1).get(url("prof_conceitos", pc.g_mat.pk), {"periodo": periodo})
        assert g.status_code == 400
    assert not ConceitoLancado.objects.exists()


def test_habilidades_por_descritor(ph):
    r = put_conceitos(ph, conceitos=lote(ph), descritor="  Ler   palavras ")
    assert r.status_code == 200 and r.json()["descritor"] == "Ler palavras"
    assert r.json()["modalidade"] == "habilidades"
    assert ConceitoLancado.objects.filter(descritor="Ler palavras").count() == 2
    vazio = api(ph.u.prof_a1).get(url("prof_conceitos", ph.g_mat.pk), {"periodo": ph.p1.pk})
    assert vazio.json()["conceitos"] == []
    outro = api(ph.u.prof_a1).get(
        url("prof_conceitos", ph.g_mat.pk), {"periodo": ph.p1.pk, "descritor": "Escrever"}
    )
    assert outro.json()["conceitos"] == []
    mesmo = api(ph.u.prof_a1).get(
        url("prof_conceitos", ph.g_mat.pk), {"periodo": ph.p1.pk, "descritor": "Ler  palavras"}
    )
    assert len(mesmo.json()["conceitos"]) == 2
    r = put_conceitos(ph, conceitos=lote(ph))  # habilidade sem descritor
    assert r.status_code == 400 and "habilidade" in str(r.json()["detalhes"])
    r = put_conceitos(ph, conceitos=lote(ph), descritor="x" * 121)
    assert r.status_code == 400


def test_conceitos_idor_escopo_csrf(pc):
    alvo = url("prof_conceitos", pc.g_mat.pk)
    corpo = {"periodo": pc.p1.pk, "conceitos": lote(pc)}
    for quem in (pc.prof2, pc.u.gestor_b1, pc.gestor_a2):
        c = api(quem)
        assert c.get(alvo, {"periodo": pc.p1.pk}).status_code in (403, 404)
        assert enviar(c, "put", alvo, corpo).status_code in (403, 404)
    assert not ConceitoLancado.objects.exists()
    assert Client().get(alvo).status_code in (401, 403)
    for escopo in ("perfil", "responsavel"):
        r = enviar(api(pc.u.prof_a1, escopo), "put", alvo, corpo)
        assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    c = Client(enforce_csrf_checks=True)
    logar(c, pc.u.prof_a1)
    assert enviar(c, "put", alvo, corpo).status_code == 403
    assert not ConceitoLancado.objects.exists()
    assert enviar(api(pc.u.prof_a1), "post", alvo, {}).status_code == 405
    assert api(pc.u.prof_a1).get(url("prof_conceitos", 999999), {"periodo": 1}).status_code == 404
