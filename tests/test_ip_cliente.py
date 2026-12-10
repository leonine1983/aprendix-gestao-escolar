"""IP do cliente atrás de proxy confiável (`apps.auditoria.ip`) e seu uso em login, OAuth,
limite da API e auditoria."""

import pytest
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from django.urls import reverse

from apps.auditoria.ip import ip_do_cliente
from config.env import redes_confiaveis

PROXY = "10.0.0.1"
CLIENTE = "203.0.113.9"


@pytest.fixture(autouse=True)
def _limpa_cache():
    cache.clear()
    yield
    cache.clear()


def ip(rf, remoto=PROXY, xff=None):
    extra = {"REMOTE_ADDR": remoto} if remoto is not None else {}
    if xff is not None:
        extra["HTTP_X_FORWARDED_FOR"] = xff
    r = rf.get("/", **extra)
    if remoto is None:
        r.META.pop("REMOTE_ADDR", None)
    return ip_do_cliente(r)


@pytest.fixture
def com_proxy(settings):
    settings.PROXIES_CONFIAVEIS = ["10.0.0.0/8", "fd00::/8"]


# --- Regra -------------------------------------------------------------------------------------


def test_sem_proxy_configurado_o_cabecalho_nunca_vale(rf, settings):
    settings.PROXIES_CONFIAVEIS = []
    assert ip(rf, xff=CLIENTE) == PROXY
    assert ip(rf, remoto="198.51.100.7", xff=CLIENTE) == "198.51.100.7"


def test_atras_de_proxy_confiavel_vale_o_cliente_do_cabecalho(rf, com_proxy):
    assert ip(rf, xff=CLIENTE) == CLIENTE


def test_sem_cabecalho_ou_vazio_vale_o_endereco_da_conexao(rf, com_proxy):
    assert ip(rf) == PROXY
    assert ip(rf, xff="") == PROXY


def test_entradas_forjadas_a_esquerda_sao_ignoradas(rf, com_proxy):
    # o atacante manda "6.6.6.6"; o proxy acrescenta o endereço real à direita
    assert ip(rf, xff=f"6.6.6.6, 7.7.7.7, {CLIENTE}") == CLIENTE


def test_cadeia_de_varios_proxies_confiaveis(rf, com_proxy):
    assert ip(rf, xff=f"6.6.6.6, {CLIENTE}, 10.0.0.2, 10.0.0.3") == CLIENTE


def test_conexao_direta_de_fora_da_lista_ignora_o_cabecalho(rf, com_proxy):
    assert ip(rf, remoto="198.51.100.7", xff="1.2.3.4") == "198.51.100.7"


def test_cadeia_so_de_proxies_devolve_o_mais_a_esquerda(rf, com_proxy):
    assert ip(rf, xff="10.0.0.5, 10.0.0.2") == "10.0.0.5"


def test_lixo_na_cadeia_nao_e_aceito(rf, com_proxy):
    assert ip(rf, xff="nao-e-ip, 10.0.0.2") == "10.0.0.2"
    assert ip(rf, xff=f"{CLIENTE}, ,") == PROXY  # entradas vazias contam como lixo


def test_cadeia_gigante_nao_anda_alem_do_limite(rf, com_proxy):
    cadeia = ", ".join(["10.0.0.9"] * 500)
    assert ip(rf, xff="6.6.6.6, " + cadeia) == "10.0.0.9"  # nunca chega ao 6.6.6.6


def test_ipv6_e_ipv4_mapeado(rf, com_proxy):
    assert ip(rf, remoto="fd00::1", xff="2001:db8::5") == "2001:db8::5"
    assert ip(rf, remoto="::ffff:10.0.0.1", xff=CLIENTE) == CLIENTE
    assert ip(rf, xff="::ffff:203.0.113.9") == CLIENTE


def test_familias_diferentes_nao_se_confundem(rf, settings):
    settings.PROXIES_CONFIAVEIS = ["10.0.0.0/8"]
    assert ip(rf, remoto="fd00::1", xff=CLIENTE) == "fd00::1"


def test_sem_requisicao_ou_sem_endereco(rf, com_proxy):
    assert ip_do_cliente(None) is None
    assert ip(rf, remoto=None, xff=CLIENTE) is None


@pytest.mark.parametrize("valor", ["nao-e-rede", "10.0.0.0/99", "300.1.1.1"])
def test_rede_invalida_na_configuracao_falha_alto(valor):
    with pytest.raises(ImproperlyConfigured, match="PROXIES_CONFIAVEIS"):
        redes_confiaveis([valor])


# --- Uso no sistema ---------------------------------------------------------------------------


def _falha_de_login(email, xff, remoto=PROXY):
    return Client().post(
        reverse("identidade:entrar"),
        {"username": email, "password": "errada"},
        REMOTE_ADDR=remoto,
        HTTP_X_FORWARDED_FOR=xff,
    )


@pytest.mark.django_db
def test_login_limita_por_cliente_real_e_nao_pelo_proxy(com_proxy, settings):
    settings.LOGIN_MAX_FALHAS_IP = 3
    for i in range(3):
        assert _falha_de_login(f"a{i}@exemplo.invalid", CLIENTE).status_code == 200
    assert _falha_de_login("x@exemplo.invalid", CLIENTE).status_code == 429
    # outro cliente atrás do MESMO proxy não é bloqueado
    assert _falha_de_login("y@exemplo.invalid", "203.0.113.77").status_code == 200


@pytest.mark.django_db
def test_login_atacante_nao_escapa_forjando_o_cabecalho(com_proxy, settings):
    settings.LOGIN_MAX_FALHAS_IP = 3
    for i in range(3):
        # o atacante muda o valor forjado a cada tentativa; o proxy acrescenta o IP real
        assert _falha_de_login(f"a{i}@exemplo.invalid", f"9.9.9.{i}, {CLIENTE}").status_code == 200
    assert _falha_de_login("z@exemplo.invalid", f"1.1.1.1, {CLIENTE}").status_code == 429


@pytest.mark.django_db
def test_sem_proxy_configurado_o_login_ignora_o_cabecalho(settings):
    settings.PROXIES_CONFIAVEIS = []
    settings.LOGIN_MAX_FALHAS_IP = 3
    for i in range(3):
        _falha_de_login(f"a{i}@exemplo.invalid", f"9.9.9.{i}")
    assert _falha_de_login("z@exemplo.invalid", "1.2.3.4").status_code == 429


@pytest.mark.django_db
def test_oauth_limita_por_cliente_real(com_proxy, settings):
    settings.OAUTH_LIMITE_TOKEN = "2/min"

    def chamar(xff):
        return Client().post(
            reverse("oauth2_provider:token"),
            {"grant_type": "authorization_code", "code": "x"},
            REMOTE_ADDR=PROXY,
            HTTP_X_FORWARDED_FOR=xff,
        )

    assert chamar(CLIENTE).status_code == 401
    assert chamar(CLIENTE).status_code == 401
    assert chamar(CLIENTE).status_code == 429
    assert chamar("203.0.113.77").status_code == 401  # outro cliente, mesmo proxy


def test_api_anonima_limita_por_cliente_real(com_proxy, monkeypatch):
    from apps.api.throttles import AnonimoPorIp

    monkeypatch.setattr(AnonimoPorIp, "THROTTLE_RATES", {"anon": "2/min"})

    def chamar(xff):
        return (
            Client()
            .get(reverse("v1:saude"), REMOTE_ADDR=PROXY, HTTP_X_FORWARDED_FOR=xff)
            .status_code
        )

    assert [chamar(f"6.6.6.6, {CLIENTE}") for _ in range(3)] == [200, 200, 429]
    assert chamar("203.0.113.77") == 200


@pytest.mark.django_db
def test_auditoria_grava_o_ip_do_cliente_real(com_proxy, rf):
    from apps.auditoria.models import RegistroAuditoria
    from apps.auditoria.services import registrar

    r = rf.get("/", REMOTE_ADDR=PROXY, HTTP_X_FORWARDED_FOR=f"6.6.6.6, {CLIENTE}")
    registrar("teste.ip", "teste", "1", request=r)
    assert RegistroAuditoria.objects.filter(acao="teste.ip").get().ip == CLIENTE
