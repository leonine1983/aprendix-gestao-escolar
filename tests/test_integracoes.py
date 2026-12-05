"""Integrações RH/Merenda: transporte seguro, contrato, mocks e agregados sem dado pessoal."""

import json
import logging
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from django.http import Http404

from apps.integracoes.common.erros import (
    IntegracaoIndisponivel,
    IntegracaoNaoAutorizada,
    RespostaInvalida,
)
from apps.integracoes.common.transporte import TAMANHO_MAXIMO, TransporteHttp
from apps.integracoes.merenda.agregados import agregados_da_escola
from apps.integracoes.merenda.cliente import ClienteMerenda, MockMerenda, chave_idempotencia
from apps.integracoes.rh.cliente import ClienteRH, MockRH
from apps.integracoes.rh.contrato import validar_lotacao
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

TOKEN = "segredo-de-teste-nao-vazar"


class Servidor:
    """Servidor local programável: respostas em fila, registra o que recebeu."""

    def __init__(self):
        self.fila, self.vistos = [], []
        dono = self

        class H(BaseHTTPRequestHandler):
            def _atender(self):
                tam = int(self.headers.get("Content-Length") or 0)
                corpo = self.rfile.read(tam) if tam else b""
                dono.vistos.append(
                    {
                        "metodo": self.command,
                        "caminho": self.path,
                        "h": dict(self.headers),
                        "corpo": corpo,
                    }
                )
                status, corpo_resp, extra = dono.fila.pop(0) if dono.fila else (200, b"{}", {})
                if status == "dorme":
                    time.sleep(extra)
                    status, corpo_resp, extra = 200, b"{}", {}
                self.send_response(status)
                for k, v in extra.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(corpo_resp)))
                self.end_headers()
                self.wfile.write(corpo_resp)

            do_GET = do_POST = do_PUT = _atender

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def fechar(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def srv():
    s = Servidor()
    yield s
    s.fechar()


def transporte(srv, **kw):
    kw.setdefault("espera", 0)
    return TransporteHttp(srv.url, TOKEN, permitir_http_local=True, **kw)


def json_(obj, status=200, **extra):
    return (status, json.dumps(obj).encode(), extra)


# --- transporte ------------------------------------------------------------------------------


def test_exige_https_e_credencial():
    with pytest.raises(ValueError):
        TransporteHttp("http://rh.exemplo.invalid", TOKEN)
    with pytest.raises(ValueError):
        TransporteHttp("http://127.0.0.1:1", TOKEN)  # laço local só com opt-in explícito
    with pytest.raises(ValueError):
        TransporteHttp("https://rh.exemplo.invalid", "")
    with pytest.raises(ValueError):
        TransporteHttp("https://rh.exemplo.invalid", TOKEN, tentativas=9)
    TransporteHttp("https://rh.exemplo.invalid", TOKEN)


def test_cabecalhos_credencial_e_id_de_requisicao(srv):
    srv.fila.append(json_({"ok": True}))
    assert transporte(srv).chamar("GET", "/v1/x") == {"ok": True}
    h = srv.vistos[0]["h"]
    assert h["Authorization"] == f"Bearer {TOKEN}" and len(h["X-Request-Id"]) == 36
    assert h["Accept"] == "application/json"


def test_credencial_nao_aparece_em_repr_nem_em_log_nem_em_erro(srv, caplog):
    caplog.set_level(logging.DEBUG)
    t = transporte(srv, tentativas=2)
    assert TOKEN not in repr(t) and TOKEN not in str(t)
    srv.fila += [json_({}, 503), json_({}, 503)]
    with pytest.raises(IntegracaoIndisponivel) as erro:
        t.chamar("GET", "/v1/x")
    assert TOKEN not in str(erro.value) and TOKEN not in caplog.text and "req=" in caplog.text


def test_get_repete_em_503_e_depois_funciona(srv):
    srv.fila += [json_({}, 503), json_({}, 502), json_({"ok": 1})]
    assert transporte(srv).chamar("GET", "/v1/x") == {"ok": 1}
    assert len(srv.vistos) == 3


def test_esgotadas_as_tentativas_vira_indisponivel(srv):
    srv.fila += [json_({}, 503)] * 3
    with pytest.raises(IntegracaoIndisponivel):
        transporte(srv).chamar("GET", "/v1/x")
    assert len(srv.vistos) == 3


def test_escrita_sem_idempotencia_nao_repete(srv):
    srv.fila += [json_({}, 503), json_({"ok": 1})]
    with pytest.raises(IntegracaoIndisponivel):
        transporte(srv).chamar("PUT", "/v1/x", json={"a": 1})
    assert len(srv.vistos) == 1


def test_escrita_com_chave_de_idempotencia_repete_com_a_mesma_chave(srv):
    srv.fila += [json_({}, 503), json_({"ok": 1})]
    r = transporte(srv).chamar("PUT", "/v1/x", json={"a": 1}, chave_idempotencia="k-1")
    assert r == {"ok": 1} and len(srv.vistos) == 2
    assert {v["h"]["Idempotency-Key"] for v in srv.vistos} == {"k-1"}
    assert json.loads(srv.vistos[1]["corpo"]) == {"a": 1}


@pytest.mark.parametrize("status", [400, 404, 422])
def test_erro_do_cliente_nao_repete(srv, status):
    srv.fila += [json_({}, status), json_({"ok": 1})]
    with pytest.raises(RespostaInvalida):
        transporte(srv).chamar("GET", "/v1/x")
    assert len(srv.vistos) == 1


@pytest.mark.parametrize("status", [401, 403])
def test_credencial_recusada_nao_repete_e_tem_erro_proprio(srv, status):
    srv.fila += [json_({}, status)]
    with pytest.raises(IntegracaoNaoAutorizada):
        transporte(srv).chamar("GET", "/v1/x")
    assert len(srv.vistos) == 1


def test_redirecionamento_nao_e_seguido(srv):
    srv.fila += [(302, b"", {"Location": "http://127.0.0.1:1/roubo"})]
    with pytest.raises(RespostaInvalida):
        transporte(srv).chamar("GET", "/v1/x")
    assert len(srv.vistos) == 1


def test_tempo_limite_vira_indisponivel_e_repete_get(srv):
    srv.fila += [("dorme", b"", 1.0), json_({"ok": 1})]
    t = TransporteHttp(srv.url, TOKEN, permitir_http_local=True, timeout=(1, 0.2), espera=0)
    assert t.chamar("GET", "/v1/x") == {"ok": 1}
    srv.fila += [("dorme", b"", 1.0)] * 3
    with pytest.raises(IntegracaoIndisponivel):
        t.chamar("GET", "/v1/x")


def test_servidor_fora_do_ar_vira_indisponivel():
    t = TransporteHttp(
        "http://127.0.0.1:9", TOKEN, permitir_http_local=True, tentativas=2, espera=0
    )
    with pytest.raises(IntegracaoIndisponivel):
        t.chamar("GET", "/v1/x")


def test_resposta_gigante_ou_nao_json_e_recusada(srv):
    srv.fila += [(200, b'"' + b"x" * (TAMANHO_MAXIMO - 1) + b'"', {})]  # JSON válido, 1 byte acima
    with pytest.raises(RespostaInvalida):
        transporte(srv).chamar("GET", "/v1/x")
    srv.fila += [(200, b"<html>oi</html>", {})]
    with pytest.raises(RespostaInvalida):
        transporte(srv).chamar("GET", "/v1/x")


def test_204_devolve_none_e_metodo_proibido_e_recusado(srv):
    srv.fila += [(204, b"", {})]
    assert transporte(srv).chamar("GET", "/v1/x") is None
    with pytest.raises(ValueError):
        transporte(srv).chamar("DELETE", "/v1/x")


# --- contrato do RH ------------------------------------------------------------------------------

BOA = {
    "id_externo": "srv-1",
    "escola_inep": "12345678",
    "inicio": "2026-02-01",
    "fim": None,
    "situacao": "ativa",
}


def test_lotacao_valida_vira_objeto():
    lot = validar_lotacao(BOA)
    assert lot.id_externo == "srv-1" and lot.inicio == date(2026, 2, 1) and lot.fim is None


@pytest.mark.parametrize(
    "mudanca",
    [
        {"salario": "9999.99"},  # dado de folha não entra
        {"cpf": "00000000000"},
        {"situacao": "demitido"},
        {"inicio": "01/02/2026"},
        {"inicio": None},
        {"fim": "2026-01-01"},  # fim antes do início
        {"id_externo": ""},
        {"id_externo": "x" * 65},
        {"escola_inep": 12345678},
    ],
)
def test_lotacao_fora_do_contrato_e_recusada(mudanca):
    with pytest.raises(RespostaInvalida):
        validar_lotacao({**BOA, **mudanca})


def test_lotacao_nao_dicionario_e_recusada():
    for ruim in (None, [], "x", 1):
        with pytest.raises(RespostaInvalida):
            validar_lotacao(ruim)


def test_cliente_rh_valida_o_lote_inteiro(srv):
    srv.fila += [json_({"lotacoes": [BOA, {**BOA, "salario": "1"}]})]
    with pytest.raises(RespostaInvalida):  # um item ruim derruba tudo
        ClienteRH(transporte(srv)).lotacoes("12345678")
    srv.fila += [json_({"lotacoes": [BOA]})]
    assert len(ClienteRH(transporte(srv)).lotacoes("12345678")) == 1
    assert "escola_inep=12345678" in srv.vistos[-1]["caminho"]
    for ruim in ({}, {"lotacoes": "x"}, [], {"lotacoes": [BOA] * 5001}):
        srv.fila += [json_(ruim)]
        with pytest.raises(RespostaInvalida):
            ClienteRH(transporte(srv)).lotacoes("1")


def test_mock_rh_registra_chamadas_e_pode_falhar():
    m = MockRH({"lotacoes": [BOA]})
    assert m.lotacoes("1")[0].situacao == "ativa" and m.chamadas == ["1"]
    with pytest.raises(IntegracaoIndisponivel):
        MockRH(erro=IntegracaoIndisponivel("fora")).lotacoes("1")


# --- Merenda ----------------------------------------------------------------------------------


@pytest.fixture
def mer(_fq):  # noqa: F811
    from apps.estrutura_academica.models import Turno

    type(_fq.t_a1).objects.filter(pk=_fq.t_a1.pk).update(turno=Turno.MATUTINO, vagas=30)
    return _fq


@pytest.mark.django_db
def test_agregados_sao_so_contagens_por_turno(mer):
    mer.a1.codigo_inep = "12345678"
    mer.a1.save()
    dados = agregados_da_escola(mer.u.gestor_a1, mer.a1.pk, mer.ano.pk)
    assert dados == {
        "escola_inep": "12345678",
        "ano_letivo": 2026,
        "turnos": [{"turno": "matutino", "estudantes": 2}],
    }
    texto = json.dumps(dados)
    assert mer.joao.nome_completo not in texto and "Fictício" not in texto


@pytest.mark.django_db
def test_agregados_contam_so_matriculas_ativas_e_da_escola(mer):
    from apps.matriculas.services import encerrar_matricula

    encerrar_matricula(mer.sec_a1, mer.m_maria.pk, "transferida", "mudou de cidade")
    dados = agregados_da_escola(mer.u.gestor_a1, mer.a1.pk, mer.ano.pk)
    assert dados["turnos"] == [{"turno": "matutino", "estudantes": 1}]
    assert dados["escola_inep"] is None  # escola sem INEP: o cliente recusará o envio


@pytest.mark.django_db
def test_agregados_nao_contam_estudantes_de_outra_escola_da_rede(mer):
    from apps.estudantes.models import Estudante
    from apps.matriculas.services import matricular

    outro = Estudante.objects.create(
        rede=mer.rede_a,
        escola_cadastro=mer.a2,
        nome_completo="Da Escola Dois",
        data_nascimento=date(2015, 5, 5),
    )
    matricular(mer.u.admin_a, outro.pk, mer.t_a2.pk, data_inicio=date(2026, 3, 2))
    dados = agregados_da_escola(mer.u.gestor_a1, mer.a1.pk, mer.ano.pk)
    assert sum(t["estudantes"] for t in dados["turnos"]) == 2  # só a escola 1


@pytest.mark.django_db
def test_agregados_exigem_gestao_e_respeitam_escopo(mer):
    from django.core.exceptions import PermissionDenied

    with pytest.raises(PermissionDenied):
        agregados_da_escola(mer.u.prof_a1, mer.a1.pk, mer.ano.pk)
    with pytest.raises(Http404):
        agregados_da_escola(mer.u.gestor_a1, mer.a2.pk, mer.ano.pk)  # outra escola
    with pytest.raises(Http404):
        agregados_da_escola(mer.u.gestor_b1, mer.a1.pk, mer.ano.pk)  # outra rede
    with pytest.raises(Http404):
        agregados_da_escola(mer.u.gestor_a1, mer.a1.pk, mer.ano_b.pk)  # ano de outra rede
    for lixo in ("x", None, 999999):
        with pytest.raises(Http404):
            agregados_da_escola(mer.u.gestor_a1, mer.a1.pk, lixo)


DADOS = {
    "escola_inep": "12345678",
    "ano_letivo": 2026,
    "turnos": [{"turno": "matutino", "estudantes": 2}],
}


def test_chave_de_idempotencia_e_estavel_e_muda_com_o_conteudo():
    outra = {**DADOS, "turnos": [{"turno": "matutino", "estudantes": 3}]}
    assert chave_idempotencia(DADOS) == chave_idempotencia(dict(reversed(list(DADOS.items()))))
    assert chave_idempotencia(DADOS) != chave_idempotencia(outra)


@pytest.mark.parametrize(
    "dados",
    [
        {**DADOS, "nomes": ["Fulano"]},  # nada além do contrato
        {**DADOS, "escola_inep": None},
        {k: v for k, v in DADOS.items() if k != "turnos"},
        {**DADOS, "turnos": [{"turno": "matutino", "estudantes": "2"}]},
        {**DADOS, "turnos": [{"turno": "matutino", "estudantes": 2, "alunos": ["a"]}]},
    ],
)
def test_cliente_merenda_recusa_envio_fora_do_contrato(srv, dados):
    with pytest.raises(RespostaInvalida):
        ClienteMerenda(transporte(srv)).enviar_agregados(dados)
    assert srv.vistos == []  # nem chega a sair da casa


def test_cliente_merenda_envia_put_idempotente_e_repete_em_falha(srv):
    srv.fila += [json_({}, 503), json_({"status": "ok"})]
    assert ClienteMerenda(transporte(srv)).enviar_agregados(DADOS) == {"status": "ok"}
    assert [v["metodo"] for v in srv.vistos] == ["PUT", "PUT"]
    assert {v["h"]["Idempotency-Key"] for v in srv.vistos} == {chave_idempotencia(DADOS)}
    assert json.loads(srv.vistos[0]["corpo"]) == DADOS


def test_mock_merenda_e_idempotente_e_pode_falhar():
    m = MockMerenda()
    m.enviar_agregados(DADOS)
    m.enviar_agregados(DADOS)
    assert len(m.recebidos) == 1
    with pytest.raises(IntegracaoIndisponivel):
        MockMerenda(erro=IntegracaoIndisponivel("fora")).enviar_agregados(DADOS)


def test_indisponibilidade_externa_nao_afeta_o_nucleo(mer):
    """Falha da Merenda/RH levanta erro próprio; matrícula e frequência não dependem delas."""
    from apps.frequencia.services import registrar_frequencia

    with pytest.raises(IntegracaoIndisponivel):
        MockRH(erro=IntegracaoIndisponivel("fora")).lotacoes("1")
    registrar_frequencia(mer.u.prof_a1, mer.g_mat.pk, date(2026, 3, 2), {mer.m_joao.pk: "presente"})


# ---------- disjuntor ----------
from apps.integracoes.common.disjuntor import Disjuntor  # noqa: E402


class Relogio:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_disjuntor_abre_depois_do_limite_e_falha_sem_tocar_a_rede():
    srv, rel = Servidor(), Relogio()
    try:
        d = Disjuntor(limite=3, espera=30, relogio=rel)
        t = TransporteHttp(srv.url, TOKEN, permitir_http_local=True, tentativas=1, disjuntor=d)
        srv.fila = [(503, b"{}", {})] * 10
        for _ in range(3):
            with pytest.raises(IntegracaoIndisponivel):
                t.chamar("GET", "x")
        assert d.aberto and len(srv.vistos) == 3
        with pytest.raises(IntegracaoIndisponivel, match="suspenso"):
            t.chamar("GET", "x")
        assert len(srv.vistos) == 3  # nada saiu pela rede
    finally:
        srv.fechar()


def test_disjuntor_duas_falhas_nao_abrem_e_sucesso_zera_a_sequencia():
    srv, rel = Servidor(), Relogio()
    try:
        d = Disjuntor(limite=3, espera=30, relogio=rel)
        t = TransporteHttp(srv.url, TOKEN, permitir_http_local=True, tentativas=1, disjuntor=d)
        srv.fila = [(503, b"{}", {})] * 2 + [(200, b"{}", {})] + [(503, b"{}", {})] * 2
        for _ in range(2):
            with pytest.raises(IntegracaoIndisponivel):
                t.chamar("GET", "x")
        t.chamar("GET", "x")
        for _ in range(2):
            with pytest.raises(IntegracaoIndisponivel):
                t.chamar("GET", "x")
        assert not d.aberto
    finally:
        srv.fechar()


def test_disjuntor_meio_aberto_prova_fecha_ou_reabre():
    srv, rel = Servidor(), Relogio()
    try:
        d = Disjuntor(limite=1, espera=30, relogio=rel)
        t = TransporteHttp(srv.url, TOKEN, permitir_http_local=True, tentativas=1, disjuntor=d)
        srv.fila = [(503, b"{}", {}), (503, b"{}", {}), (200, b"{}", {})]
        with pytest.raises(IntegracaoIndisponivel):
            t.chamar("GET", "x")
        rel.t += 29.9  # ainda aberto
        with pytest.raises(IntegracaoIndisponivel, match="suspenso"):
            t.chamar("GET", "x")
        rel.t += 0.2  # prazo vencido: a prova passa, falha e reabre por mais 30 s
        with pytest.raises(IntegracaoIndisponivel, match="com falha"):
            t.chamar("GET", "x")
        with pytest.raises(IntegracaoIndisponivel, match="suspenso"):
            t.chamar("GET", "x")
        rel.t += 31
        assert t.chamar("GET", "x") == {}
        assert not d.aberto and len(srv.vistos) == 3
    finally:
        srv.fechar()


def test_disjuntor_so_uma_prova_por_vez_e_recusa_nao_conta():
    rel = Relogio()
    d = Disjuntor(limite=1, espera=10, relogio=rel)
    d.falha()
    rel.t += 11
    d.antes()  # a prova
    with pytest.raises(IntegracaoIndisponivel):
        d.antes()  # segunda chamada simultânea é barrada
    d.cancelar_prova()
    d.antes()  # liberada
    d.sucesso()
    assert not d.aberto
    srv = Servidor()
    try:
        d2 = Disjuntor(limite=2, espera=10, relogio=rel)
        t = TransporteHttp(srv.url, TOKEN, permitir_http_local=True, tentativas=1, disjuntor=d2)
        srv.fila = [(403, b"{}", {}), (503, b"{}", {}), (404, b"{}", {}), (503, b"{}", {})]
        for exc in (IntegracaoNaoAutorizada, IntegracaoIndisponivel, RespostaInvalida,
                    IntegracaoIndisponivel):  # fmt: skip
            with pytest.raises(exc):
                t.chamar("GET", "x")
        assert not d2.aberto  # recusas zeram a sequência; nunca houve 2 indisponibilidades seguidas
    finally:
        srv.fechar()


def test_disjuntor_parametros_invalidos_e_erro_local_libera_prova():
    with pytest.raises(ValueError):
        Disjuntor(limite=0)
    with pytest.raises(ValueError):
        Disjuntor(espera=0)
    rel = Relogio()
    d = Disjuntor(limite=1, espera=10, relogio=rel)
    srv = Servidor()
    try:
        t = TransporteHttp(srv.url, TOKEN, permitir_http_local=True, tentativas=1, disjuntor=d)
        d.falha()
        rel.t += 11
        with pytest.raises(ValueError):
            t.chamar("DELETE", "x")  # erro local na prova
        t.chamar("GET", "x")  # a prova não ficou presa
        assert not d.aberto
    finally:
        srv.fechar()
