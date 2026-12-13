"""Provedor Gemini: contrato da chamada, falhas sem vazamento e travas de produção. Sem rede."""

# ruff: noqa: F811
import json

import pytest
import requests
from django.core.exceptions import ImproperlyConfigured

from apps.ia import provedores, services
from apps.ia.models import ConfiguracaoIA, Estado, Sugestao
from apps.ia.provedores import ProvedorErro, ProvedorGemini
from apps.ia.services import IAIndisponivel, solicitar
from tests.test_config_seguranca import AMBIENTE_PROD_VALIDO, _rodar_prod
from tests.test_ia import PEDIDO
from tests.test_matriculas import esc as _esc_base  # noqa: F401

CHAVE = "chave-ficticia-so-para-teste-123"
OK = {
    "candidates": [{"content": {"parts": [{"text": "Plano "}, {"text": "de aula."}]}}],
    "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 7},
}


class Resp:
    def __init__(self, status=200, dados=None, bruto=None):
        self.status_code = status
        self.content = bruto if bruto is not None else json.dumps(dados).encode()
        self._dados = dados

    def json(self):
        if self._dados is None:
            raise ValueError("não é JSON")
        return self._dados


class Sessao:
    def __init__(self, resposta=None, erro=None):
        self.resposta, self.erro, self.chamadas = resposta, erro, []

    def post(self, url, **kw):
        self.chamadas.append((url, kw))
        if self.erro:
            raise self.erro
        return self.resposta


def prov(sessao):
    return ProvedorGemini(CHAVE, "modelo-x", sessao)


def test_chamada_separa_instrucao_de_conteudo_e_poe_a_chave_so_no_cabecalho():
    s = Sessao(Resp(dados=OK))
    r = prov(s).gerar("INSTRUCAO FIXA", "CONTEUDO DO USUARIO")
    url, kw = s.chamadas[0]
    assert url.startswith("https://generativelanguage.googleapis.com/")
    assert url.endswith("/models/modelo-x:generateContent")
    assert CHAVE not in url and kw["headers"] == {"x-goog-api-key": CHAVE}
    assert kw["json"]["systemInstruction"]["parts"][0]["text"] == "INSTRUCAO FIXA"
    assert kw["json"]["contents"][0]["parts"][0]["text"] == "CONTEUDO DO USUARIO"
    assert "CONTEUDO" not in json.dumps(kw["json"]["systemInstruction"])
    assert kw["json"]["generationConfig"]["maxOutputTokens"] == 1500
    assert kw["timeout"] == (3.05, 30)
    assert (r.texto, r.tokens_entrada, r.tokens_saida) == ("Plano de aula.", 12, 7)


@pytest.mark.parametrize(
    "resposta",
    [
        Resp(status=429, dados={"error": {"message": "cota " + CHAVE}}),
        Resp(status=500, dados={}),
        Resp(status=503, dados=OK),
        Resp(dados={"candidates": []}),
        Resp(dados={}),
        Resp(dados={"promptFeedback": {"blockReason": "SAFETY"}, **OK}),
        Resp(status=200, dados=None, bruto=b"<html>"),
        Resp(dados=OK, bruto=b"x" * 1_000_001),
        Resp(dados={"candidates": [{"content": {}}]}),
    ],
)
def test_resposta_ruim_vira_erro_generico(resposta):
    with pytest.raises(ProvedorErro) as e:
        prov(Sessao(resposta)).gerar("i", "c")
    assert CHAVE not in str(e.value) and "cota" not in str(e.value)


@pytest.mark.parametrize(
    "erro", [requests.Timeout("lento " + CHAVE), requests.ConnectionError(CHAVE)]
)
def test_falha_de_rede_nao_vaza_a_chave_nem_encadeia_a_causa(erro):
    with pytest.raises(ProvedorErro) as e:
        prov(Sessao(erro=erro)).gerar("i", "c")
    assert CHAVE not in str(e.value) and e.value.__cause__ is None


def test_sem_chave_ou_modelo_nao_instancia():
    for chave, modelo in (("", "m"), (CHAVE, ""), ("", "")):
        with pytest.raises(ImproperlyConfigured):
            ProvedorGemini(chave, modelo)


@pytest.mark.django_db
def test_provedor_configurado_le_so_do_settings(settings):
    settings.IA_PROVEDOR, settings.GEMINI_API_KEY, settings.GEMINI_MODELO = "gemini", CHAVE, "m"
    p = provedores.provedor_configurado()
    assert p.nome == "gemini" and p._chave == CHAVE and p._modelo == "m"
    settings.GEMINI_API_KEY = ""
    with pytest.raises(ImproperlyConfigured):
        provedores.provedor_configurado()


def test_pelo_servico_falha_do_gemini_vira_rascunho_falhou_e_mensagem_generica(
    _esc_base,
    settings,
    monkeypatch,  # noqa: F811
):
    e = _esc_base
    settings.IA_HABILITADA = True
    ConfiguracaoIA.objects.create(rede=e.rede_a, habilitada=True)
    monkeypatch.setattr(
        services, "provedor_configurado", lambda: prov(Sessao(erro=requests.Timeout(CHAVE)))
    )
    with pytest.raises(IAIndisponivel) as exc:
        solicitar(e.u.prof_a1, e.a1.pk, "atividade", PEDIDO)
    assert CHAVE not in str(exc.value)
    assert Sugestao.objects.get().estado == Estado.FALHOU


def test_pelo_servico_sucesso_gera_rascunho_pendente_do_gemini(
    _esc_base,
    settings,
    monkeypatch,  # noqa: F811
):
    e = _esc_base
    settings.IA_HABILITADA = True
    ConfiguracaoIA.objects.create(rede=e.rede_a, habilitada=True)
    s = Sessao(Resp(dados=OK))
    monkeypatch.setattr(services, "provedor_configurado", lambda: prov(s))
    sug = solicitar(e.u.prof_a1, e.a1.pk, "atividade", PEDIDO)
    assert (sug.provedor, sug.estado, sug.texto) == ("gemini", Estado.PENDENTE, "Plano de aula.")
    corpo = s.chamadas[0][1]["json"]
    conteudo = corpo["contents"][0]["parts"][0]["text"]
    assert conteudo.startswith(services.MARCADORES[0]) and PEDIDO in conteudo
    assert PEDIDO not in json.dumps(corpo["systemInstruction"], ensure_ascii=False)


# --- Travas de produção ------------------------------------------------------------------------

BASE = {
    **AMBIENTE_PROD_VALIDO,
    "IA_HABILITADA": "true",
    "IA_PROVEDOR": "gemini",
    "GEMINI_API_KEY": CHAVE,
    "GEMINI_MODELO": "m",
    "GEMINI_PLANO": "pago",
}


def _prod(**mudancas):
    amb = {**BASE, **mudancas}
    amb = {k: v for k, v in amb.items() if v is not None}
    return _rodar_prod(amb, "import config.settings.prod")


def test_producao_gemini_pago_completo_sobe():
    assert _prod().returncode == 0


@pytest.mark.parametrize(
    ("mudanca", "palavra"),
    [
        ({"GEMINI_API_KEY": None}, "GEMINI_API_KEY"),
        ({"GEMINI_MODELO": None}, "GEMINI_MODELO"),
        ({"GEMINI_PLANO": None}, "GEMINI_PLANO"),
        ({"GEMINI_PLANO": "talvez"}, "GEMINI_PLANO"),
        ({"GEMINI_PLANO": "gratuito"}, "GEMINI_ACEITA_GRATUITO_EM_PRODUCAO"),
    ],
)
def test_producao_gemini_recusa_configuracao_incompleta_ou_gratuita_sem_aceite(mudanca, palavra):
    r = _prod(**mudanca)
    assert r.returncode != 0 and palavra in r.stderr and CHAVE not in r.stderr


def test_producao_gemini_gratuito_com_aceite_explicito_sobe():
    assert _prod(GEMINI_PLANO="gratuito", GEMINI_ACEITA_GRATUITO_EM_PRODUCAO="true").returncode == 0
