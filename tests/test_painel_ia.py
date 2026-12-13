"""Painel da plataforma de IA: acesso, validação, segredo cifrado, precedência e teste."""

# ruff: noqa: F811
import json

import pytest
import requests
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.ia import plataforma, provedores, segredos, services
from apps.ia.models import ConfiguracaoIA, ConfiguracaoPlataformaIA, Estado, Sugestao
from tests.helpers import logar
from tests.test_ia import PEDIDO
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db
CHAVE = "AIza-chave-ficticia-so-para-teste-WXYZ"
URL = "portal:plataforma_ia"
OK = {
    "candidates": [{"content": {"parts": [{"text": "OK"}]}}],
    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1},
}


@pytest.fixture
def mestra(settings):
    settings.SEGREDOS_CHAVES = [Fernet.generate_key().decode()]
    return settings.SEGREDOS_CHAVES[0]


def gem(**kw):
    base = dict(
        habilitada=True, provedor="gemini", modelo="modelo-x", plano="pago", nova_chave=CHAVE
    )
    return {**base, **kw}


def adm(e):
    return e.u.superuser


class FalsoPost:
    def __init__(self, status=200, dados=OK, erro=None):
        self.status, self.dados, self.erro, self.chamadas = status, dados, erro, []

    def __call__(self, url, **kw):
        self.chamadas.append((url, kw))
        if self.erro:
            raise self.erro

        class R:
            status_code = self.status
            content = json.dumps(self.dados).encode()

            def json(_s):
                return self.dados

        return R()


# --- Acesso ------------------------------------------------------------------------------------


def test_so_superusuario_acessa_os_demais_veem_404(_esc_base):
    e = _esc_base
    for quem in (e.u.prof_a1, e.u.gestor_a1, e.u.admin_a, e.u.sem_vinculo):
        assert logar(Client(), quem).get(reverse(URL)).status_code == 404
        assert logar(Client(), quem).post(reverse(URL), {"acao": "salvar"}).status_code == 404
    assert not ConfiguracaoPlataformaIA.objects.exists()
    assert Client().get(reverse(URL)).status_code == 302  # anônimo vai para o login


def test_superusuario_sem_segundo_fator_vai_para_a_verificacao(_esc_base):
    c = Client()
    c.force_login(adm(_esc_base))  # sessão sem MFA verificado
    r = c.get(reverse(URL))
    assert r.status_code == 302 and "mfa" in r.url


def test_servico_recusa_quem_nao_e_superusuario_ou_esta_sem_mfa(_esc_base, mestra):
    e = _esc_base
    for quem in (e.u.admin_a, e.u.prof_a1):
        with pytest.raises(Http404):
            plataforma.salvar(quem, **gem())
        with pytest.raises(Http404):
            plataforma.testar(quem)
    from apps.identidade.models import Usuario

    sem_mfa = Usuario.objects.get(pk=adm(e).pk)  # instância sem is_verified
    with pytest.raises(PermissionDenied):
        plataforma.salvar(sem_mfa, **gem())


def test_tela_abre_para_superusuario_e_painel_mostra_o_link(_esc_base):
    c = logar(Client(), adm(_esc_base))
    assert c.get(reverse(URL)).status_code == 200
    assert reverse(URL) in c.get(reverse("portal:painel")).content.decode()
    gestor = logar(Client(), _esc_base.u.gestor_a1).get(reverse("portal:painel"))
    assert reverse(URL) not in gestor.content.decode()


def test_post_sem_csrf_e_recusado(_esc_base):
    c = logar(Client(enforce_csrf_checks=True), adm(_esc_base))
    assert c.post(reverse(URL), {"acao": "salvar", "provedor": "simulado"}).status_code == 403


# --- Validação ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mudanca",
    [
        {"provedor": "outro"},
        {"modelo": ""},
        {"modelo": "dois espacos"},
        {"modelo": "m" * 81},
        {"plano": ""},
        {"plano": "talvez"},
        {"plano": "gratuito"},  # sem aceite
        {"nova_chave": "com espaco"},
        {"nova_chave": "k" * 201},
    ],
)
def test_validacoes_recusam_e_nao_gravam(_esc_base, mestra, mudanca):
    with pytest.raises(ValidationError):
        plataforma.salvar(_vivo(_esc_base), **gem(**mudanca))
    assert not ConfiguracaoPlataformaIA.objects.exists()


def _vivo(e):
    u = adm(e)
    u.is_verified = lambda: True
    return u


def test_gratuito_com_aceite_grava_e_registra_o_aceite(_esc_base, mestra):
    c = plataforma.salvar(_vivo(_esc_base), **gem(plano="gratuito", aceita_gratuito=True))
    assert c.aceita_gratuito
    depois = RegistroAuditoria.objects.get(acao="ia.plataforma_configurada").depois
    assert depois["plano"] == "gratuito" and depois["aceita_gratuito"] is True


def test_aceite_nao_fica_marcado_se_o_plano_for_pago(_esc_base, mestra):
    c = plataforma.salvar(_vivo(_esc_base), **gem(plano="pago", aceita_gratuito=True))
    assert not c.aceita_gratuito


def test_simulado_ligado_so_em_desenvolvimento(_esc_base, settings):
    u = _vivo(_esc_base)
    settings.DEBUG = False
    with pytest.raises(ValidationError):
        plataforma.salvar(u, habilitada=True, provedor="simulado")
    plataforma.salvar(u, habilitada=False, provedor="simulado")  # desligado pode
    settings.DEBUG = True
    plataforma.salvar(u, habilitada=True, provedor="simulado")


def test_ligar_gemini_sem_nenhuma_chave_e_recusado(_esc_base, mestra, settings):
    settings.GEMINI_API_KEY = ""
    with pytest.raises(ValidationError):
        plataforma.salvar(_vivo(_esc_base), **gem(nova_chave=""))
    settings.GEMINI_API_KEY = "chave-do-ambiente"
    plataforma.salvar(_vivo(_esc_base), **gem(nova_chave=""))  # vale a do ambiente


def test_guardar_chave_exige_chave_mestra(_esc_base, settings):
    settings.SEGREDOS_CHAVES = []
    with pytest.raises(ValidationError) as e:
        plataforma.salvar(_vivo(_esc_base), **gem())
    assert CHAVE not in str(e.value)
    assert not ConfiguracaoPlataformaIA.objects.exists()


# --- Segredo -----------------------------------------------------------------------------------


def test_chave_fica_cifrada_e_nao_aparece_em_lugar_nenhum(_esc_base, mestra):
    u = _vivo(_esc_base)
    c = plataforma.salvar(u, **gem())
    assert CHAVE not in c.chave_cifrada and c.chave_final == CHAVE[-4:]
    assert segredos.decifrar(c.chave_cifrada) == CHAVE
    assert CHAVE not in repr(c) and c.chave_cifrada not in repr(c)
    for r in RegistroAuditoria.objects.all():
        texto = json.dumps([r.antes, r.depois, r.contexto])
        assert CHAVE not in texto and c.chave_cifrada not in texto
    assert RegistroAuditoria.objects.get(acao="ia.plataforma_configurada").contexto == {
        "segredo_alterado": True
    }
    cliente = logar(Client(), u)
    html = cliente.get(reverse(URL)).content.decode()
    assert CHAVE not in html and c.chave_cifrada not in html and CHAVE[-4:] in html
    r = cliente.post(
        reverse(URL),
        {"acao": "salvar", "provedor": "gemini", "modelo": "m", "plano": "pago", "chave": "x" * 8},
    )
    assert CHAVE not in r.content.decode()


def test_chave_em_branco_mantem_e_remover_apaga(_esc_base, mestra, settings):
    settings.GEMINI_API_KEY = ""
    u = _vivo(_esc_base)
    antes = plataforma.salvar(u, **gem()).chave_cifrada
    c = plataforma.salvar(u, **gem(nova_chave="", modelo="outro"))
    assert c.chave_cifrada == antes and c.modelo == "outro"
    assert (
        RegistroAuditoria.objects.filter(acao="ia.plataforma_configurada")
        .latest("pk")
        .contexto["segredo_alterado"]
        is False
    )
    c = plataforma.salvar(u, **gem(habilitada=False, nova_chave="", remover_chave=True))
    assert c.chave_cifrada == "" and c.chave_final == ""


def test_rotacao_da_chave_mestra_continua_decifrando(_esc_base, settings):
    antiga, nova = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    settings.SEGREDOS_CHAVES = [antiga]
    plataforma.salvar(_vivo(_esc_base), **gem())
    settings.SEGREDOS_CHAVES = [nova, antiga]
    assert plataforma.efetiva().chave == CHAVE
    settings.SEGREDOS_CHAVES = [nova]  # perdeu a antiga: ilegível, falha segura
    assert plataforma.efetiva().chave == ""


def test_chave_mestra_invalida_falha_sem_vazar(settings):
    settings.SEGREDOS_CHAVES = ["isto-nao-e-uma-chave-fernet"]
    assert not segredos.disponivel()
    with pytest.raises(segredos.SegredoIndisponivel):
        segredos.cifrar(CHAVE)


# --- Precedência e uso -------------------------------------------------------------------------


def test_sem_linha_vale_o_ambiente_com_linha_vale_o_painel(_esc_base, mestra, settings):
    settings.IA_HABILITADA, settings.IA_PROVEDOR = True, "simulado"
    assert plataforma.efetiva().origem == "ambiente" and plataforma.habilitada_globalmente()
    plataforma.salvar(_vivo(_esc_base), **gem(habilitada=False))
    e = plataforma.efetiva()
    assert e.origem == "painel" and not e.habilitada and e.provedor == "gemini"
    assert not plataforma.habilitada_globalmente()  # o painel desligou, apesar do ambiente


def test_servico_de_ia_usa_o_provedor_e_a_chave_do_painel(_esc_base, mestra, monkeypatch):
    e = _esc_base
    plataforma.salvar(_vivo(e), **gem())
    ConfiguracaoIA.objects.create(rede=e.rede_a, habilitada=True)
    falso = FalsoPost(dados={**OK, "candidates": [{"content": {"parts": [{"text": "Rascunho."}]}}]})
    monkeypatch.setattr(requests, "post", falso)
    sug = services.solicitar(e.u.prof_a1, e.a1.pk, "atividade", PEDIDO)
    assert (sug.provedor, sug.estado, sug.texto) == ("gemini", Estado.PENDENTE, "Rascunho.")
    url, kw = falso.chamadas[0]
    assert url.endswith("/models/modelo-x:generateContent")
    assert kw["headers"] == {"x-goog-api-key": CHAVE} and CHAVE not in url


def test_painel_desligado_bloqueia_mesmo_com_rede_habilitada(_esc_base, mestra, settings):
    e = _esc_base
    settings.IA_HABILITADA = True
    plataforma.salvar(_vivo(e), **gem(habilitada=False))
    ConfiguracaoIA.objects.create(rede=e.rede_a, habilitada=True)
    with pytest.raises(PermissionDenied):
        services.solicitar(e.u.prof_a1, e.a1.pk, "atividade", PEDIDO)
    assert not Sugestao.objects.exists()


def test_provedor_configurado_sem_chave_utilizavel_recusa(_esc_base, mestra, settings):
    settings.GEMINI_API_KEY = ""
    plataforma.salvar(_vivo(_esc_base), **gem())
    ConfiguracaoPlataformaIA.objects.update(chave_cifrada="lixo")
    with pytest.raises(Exception, match="Gemini exige"):
        provedores.provedor_configurado()


# --- Teste de conexão --------------------------------------------------------------------------


def test_teste_de_conexao_ok_audita_sem_conteudo(_esc_base, mestra, monkeypatch):
    u = _vivo(_esc_base)
    plataforma.salvar(u, **gem())
    falso = FalsoPost()
    monkeypatch.setattr(requests, "post", falso)
    ok, msg = plataforma.testar(u)
    assert ok and "funcionou" in msg
    corpo = json.dumps(falso.chamadas[0][1]["json"], ensure_ascii=False)
    assert "teste de conexão" in corpo
    r = RegistroAuditoria.objects.get(acao="ia.teste_conexao")
    assert r.contexto == {"provedor": "gemini", "ok": True, "origem": "painel"}


@pytest.mark.parametrize(
    "falso",
    [
        FalsoPost(status=403, dados={"error": {"message": "chave " + CHAVE}}),
        FalsoPost(erro=requests.Timeout(CHAVE)),
        FalsoPost(dados={"candidates": []}),
    ],
)
def test_teste_com_falha_nao_expoe_detalhe_nem_chave(_esc_base, mestra, monkeypatch, falso):
    u = _vivo(_esc_base)
    plataforma.salvar(u, **gem())
    monkeypatch.setattr(requests, "post", falso)
    ok, msg = plataforma.testar(u)
    assert not ok and CHAVE not in msg and "403" not in msg
    assert RegistroAuditoria.objects.get(acao="ia.teste_conexao").contexto["ok"] is False


def test_teste_tem_intervalo_minimo(_esc_base, mestra, monkeypatch):
    u = _vivo(_esc_base)
    plataforma.salvar(u, **gem())
    falso = FalsoPost()
    monkeypatch.setattr(requests, "post", falso)
    plataforma.testar(u)
    with pytest.raises(ValidationError):
        plataforma.testar(u)
    assert len(falso.chamadas) == 1


def test_tela_fluxo_completo_salvar_e_testar(_esc_base, mestra, monkeypatch):
    c = logar(Client(), adm(_esc_base))
    r = c.post(
        reverse(URL),
        {
            "acao": "salvar",
            "habilitada": "on",
            "provedor": "gemini",
            "modelo": "modelo-x",
            "plano": "pago",
            "chave": CHAVE,
        },
    )
    assert r.status_code == 302 and r.url.endswith("?salvo=1")
    monkeypatch.setattr(requests, "post", FalsoPost())
    html = c.post(reverse(URL), {"acao": "testar"}).content.decode()
    assert "Conexão funcionou" in html and CHAVE not in html
    erro = c.post(
        reverse(URL),
        {
            "acao": "salvar",
            "habilitada": "on",
            "provedor": "gemini",
            "modelo": "m",
            "plano": "gratuito",
        },
    )
    assert erro.status_code == 200 and "aceitar os riscos" in erro.content.decode()
