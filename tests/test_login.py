"""Login, limite de tentativas e abuso."""

import re
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from apps.identidade.models import TentativaLogin, Usuario

pytestmark = pytest.mark.django_db

EMAIL = "ana@exemplo.invalid"
SENHA = "senha-gerada-so-para-teste-0003"
ERRADA = "senha-errada-so-para-teste-9999"


@pytest.fixture
def ana():
    return Usuario.objects.create_user(email=EMAIL, password=SENHA)


def _entrar(client, email=EMAIL, senha=SENHA, **extra):
    dados = {"username": email, "password": senha}
    dados.update(extra.pop("dados", {}))
    return client.post(reverse("identidade:entrar"), dados, **extra)


def _autenticado(client):
    return "_auth_user_id" in client.session


def _sem_csrf(html):
    return re.sub(r'name="csrfmiddlewaretoken" value="[^"]+"', "", html)


# --- Página ----------------------------------------------------------------------------


def test_pagina_de_login_e_acessivel(client):
    resposta = client.get(reverse("identidade:entrar"))
    html = resposta.content.decode()
    assert resposta.status_code == 200
    assert "csrfmiddlewaretoken" in html
    assert 'lang="pt-br"' in html
    assert 'for="id_username"' in html
    assert 'for="id_password"' in html
    assert 'autocomplete="current-password"' in html


# --- Fluxo normal -------------------------------------------------------------------------


def test_login_correto_autentica_e_audita(client, ana):
    resposta = _entrar(client)
    assert resposta.status_code == 302
    assert resposta.url == "/escolas/"
    assert _autenticado(client)
    registro = RegistroAuditoria.objects.get(acao="login.sucesso")
    assert registro.usuario_id == ana.pk
    assert TentativaLogin.objects.filter(email=EMAIL, sucesso=True).count() == 1


def test_login_sem_diferenciar_maiusculas(client, ana):
    assert _entrar(client, "ANA@Exemplo.Invalid").status_code == 302
    assert _autenticado(client)


def test_senha_errada_nao_autentica_e_audita_sem_senha(client, ana):
    resposta = _entrar(client, senha=ERRADA)
    assert resposta.status_code == 200
    assert not _autenticado(client)
    registro = RegistroAuditoria.objects.get(acao="login.falhou")
    assert registro.contexto == {"email_informado": EMAIL}
    # A senha digitada não pode aparecer em nenhuma tabela de rastro.
    rastro = str(list(RegistroAuditoria.objects.values())) + str(
        list(TentativaLogin.objects.values())
    )
    assert ERRADA not in rastro
    assert SENHA not in rastro


def test_usuario_inativo_nao_entra_e_conta_como_falha(client):
    Usuario.objects.create_user(email="off@exemplo.invalid", password=SENHA, is_active=False)
    assert _entrar(client, "off@exemplo.invalid").status_code == 200
    assert not _autenticado(client)
    assert TentativaLogin.objects.filter(email="off@exemplo.invalid", sucesso=False).count() == 1


# --- Enumeração de usuários -----------------------------------------------------------------


def test_conta_inexistente_e_senha_errada_sao_indistinguiveis(ana):
    existente = _entrar(Client(), EMAIL, ERRADA)
    inexistente = _entrar(Client(), "ninguem@exemplo.invalid", ERRADA)
    assert existente.status_code == inexistente.status_code == 200
    assert _sem_csrf(existente.content.decode()) == _sem_csrf(inexistente.content.decode()).replace(
        "ninguem@exemplo.invalid", EMAIL
    )


# --- Limite por e-mail ------------------------------------------------------------------------


def test_bloqueia_apos_cinco_falhas_mesmo_com_senha_certa(client, ana):
    for _ in range(5):
        assert _entrar(client, senha=ERRADA).status_code == 200
    resposta = _entrar(client, senha=SENHA)  # senha correta, mas bloqueado
    assert resposta.status_code == 429
    assert "Muitas tentativas" in resposta.content.decode()
    assert not _autenticado(client)


def test_bloqueio_nao_verifica_nem_registra_novas_tentativas(client, ana):
    for _ in range(5):
        _entrar(client, senha=ERRADA)
    tentativas = TentativaLogin.objects.count()
    registros = RegistroAuditoria.objects.count()
    for _ in range(10):
        assert _entrar(client, senha=ERRADA).status_code == 429
    assert TentativaLogin.objects.count() == tentativas
    assert RegistroAuditoria.objects.count() == registros


def test_bloqueio_tambem_vale_para_email_inexistente(client):
    for _ in range(5):
        assert _entrar(client, "fantasma@exemplo.invalid", ERRADA).status_code == 200
    assert _entrar(client, "fantasma@exemplo.invalid", ERRADA).status_code == 429


def test_contagem_ignora_maiusculas_no_email(client, ana):
    for variante in ["ANA@exemplo.invalid", "Ana@Exemplo.invalid", "ana@exemplo.invalid"] * 2:
        _entrar(client, variante, ERRADA)
    assert _entrar(client, EMAIL, SENHA).status_code == 429


def test_bloqueio_expira_apos_a_janela(client, ana):
    for _ in range(5):
        _entrar(client, senha=ERRADA)
    assert _entrar(client).status_code == 429
    TentativaLogin.objects.update(criado_em=timezone.now() - timedelta(hours=2))
    assert _entrar(client).status_code == 302


def test_sucesso_zera_a_contagem_de_falhas(client, ana):
    for _ in range(4):
        _entrar(client, senha=ERRADA)
    assert _entrar(client).status_code == 302  # sucesso
    client.post(reverse("identidade:sair"))
    for _ in range(4):  # 4 novas falhas: ainda abaixo do limite
        assert _entrar(client, senha=ERRADA).status_code == 200
    assert _entrar(client).status_code == 302


def test_falhas_de_uma_conta_nao_bloqueiam_outra_do_mesmo_ip(client, ana):
    Usuario.objects.create_user(email="bia@exemplo.invalid", password=SENHA)
    for _ in range(5):
        _entrar(client, EMAIL, ERRADA)
    assert _entrar(client, EMAIL, SENHA).status_code == 429
    assert _entrar(client, "bia@exemplo.invalid", SENHA).status_code == 302


# --- Limite por IP e cabeçalho forjado ------------------------------------------------------


def test_bloqueia_ip_que_tenta_muitas_contas(client):
    for i in range(20):
        assert _entrar(client, f"alvo{i}@exemplo.invalid", ERRADA).status_code == 200
    assert _entrar(client, "outra@exemplo.invalid", ERRADA).status_code == 429


def test_x_forwarded_for_forjado_nao_escapa_do_limite_por_ip(client):
    for i in range(20):
        _entrar(
            client, f"alvo{i}@exemplo.invalid", ERRADA, headers={"X-Forwarded-For": f"9.9.9.{i}"}
        )
    resposta = _entrar(
        client, "nova@exemplo.invalid", ERRADA, headers={"X-Forwarded-For": "1.2.3.4"}
    )
    assert resposta.status_code == 429


def test_outro_ip_nao_e_afetado(client):
    for i in range(20):
        _entrar(client, f"alvo{i}@exemplo.invalid", ERRADA)
    resposta = _entrar(client, "legitimo@exemplo.invalid", ERRADA, REMOTE_ADDR="10.20.30.40")
    assert resposta.status_code == 200


# --- Entradas hostis -------------------------------------------------------------------------


def test_email_gigante_nao_quebra_e_e_truncado(client):
    resposta = _entrar(client, "a" * 5000 + "@exemplo.invalid", ERRADA)
    assert resposta.status_code == 200
    assert max(len(t.email) for t in TentativaLogin.objects.all()) <= 254


def test_campos_ausentes_nao_quebram(client):
    resposta = client.post(reverse("identidade:entrar"), {})
    assert resposta.status_code == 200
    assert not _autenticado(client)


def test_injecao_de_sql_no_email_e_so_texto(client, ana):
    resposta = _entrar(client, "' OR '1'='1' --", ERRADA)
    assert resposta.status_code == 200
    assert not _autenticado(client)
    assert Usuario.objects.count() == 1


def test_csrf_e_exigido_no_login(ana):
    cliente = Client(enforce_csrf_checks=True)
    assert _entrar(cliente).status_code == 403
    assert not _autenticado(cliente)


# --- Redirecionamento -------------------------------------------------------------------------


def test_redirect_para_outro_dominio_e_ignorado(client, ana):
    resposta = _entrar(client, dados={"next": "https://malicioso.invalid/roubo"})
    assert resposta.status_code == 302
    assert resposta.url == "/escolas/"


def test_redirect_interno_e_respeitado(client, ana):
    resposta = _entrar(client, dados={"next": "/escolas/1/"})
    assert resposta.url == "/escolas/1/"


# --- Logout ---------------------------------------------------------------------------------


def test_logout_por_get_e_recusado(client, ana):
    _entrar(client)
    assert client.get(reverse("identidade:sair")).status_code == 405
    assert _autenticado(client)


def test_logout_por_post_encerra_a_sessao(client, ana):
    _entrar(client)
    resposta = client.post(reverse("identidade:sair"))
    assert resposta.status_code == 302
    assert not _autenticado(client)


def test_sessao_e_renovada_no_login(client, ana):
    client.get(reverse("identidade:entrar"))
    antes = client.cookies.get("sessionid")
    _entrar(client)
    depois = client.cookies.get("sessionid")
    assert depois is not None
    assert antes is None or antes.value != depois.value


# --- Manutenção -------------------------------------------------------------------------------


def test_comando_limpa_so_tentativas_antigas():
    velha = TentativaLogin.objects.create(email="a@x.invalid", sucesso=False)
    nova = TentativaLogin.objects.create(email="b@x.invalid", sucesso=False)
    TentativaLogin.objects.filter(pk=velha.pk).update(criado_em=timezone.now() - timedelta(days=45))
    saida = StringIO()
    call_command("limpar_tentativas_login", "--dias", "30", stdout=saida)
    assert "1 tentativa" in saida.getvalue()
    assert list(TentativaLogin.objects.values_list("pk", flat=True)) == [nova.pk]
