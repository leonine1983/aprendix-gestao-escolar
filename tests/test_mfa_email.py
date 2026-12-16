"""Recuperação do MFA por código enviado ao e-mail."""

import re
import threading
import time

import pytest
from django.db import connection
from django.test import Client
from django.urls import reverse
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from tests.helpers import logar

pytestmark = pytest.mark.django_db


@pytest.fixture
def usuario(client, cenario):
    u = cenario.u.gestor_a1
    TOTPDevice.objects.create(user=u, name="d", confirmed=True)
    logar(client, u, mfa=False)
    return u


def _pedir(client):
    return client.post(reverse("identidade:mfa_email"), {"acao": "enviar"})


def _codigo(mailoutbox):
    return re.search(r"\b(\d{6})\b", mailoutbox[0].body).group(1)


def test_codigo_vai_para_o_email_e_leva_a_novo_cadastro(client, usuario, mailoutbox):
    assert _pedir(client).status_code == 200
    assert mailoutbox[0].to == [usuario.email]
    resposta = client.post(reverse("identidade:mfa_email"), {"codigo": _codigo(mailoutbox)})
    assert resposta.status_code == 302
    assert resposta["Location"].startswith(reverse("identidade:mfa_configurar"))
    assert not TOTPDevice.objects.filter(user=usuario).exists()
    assert not EmailDevice.objects.filter(user=usuario).exists()
    assert client.get(resposta["Location"]).status_code == 200
    # O código do e-mail não conta como segundo fator: o acesso continua fechado.
    assert client.get(reverse("instituicoes:lista")).status_code == 403
    assert len(mailoutbox) == 2  # código e aviso


def test_codigo_errado_nao_remove_nada(client, usuario, mailoutbox):
    _pedir(client)
    errado = "000000" if _codigo(mailoutbox) != "000000" else "111111"
    resposta = client.post(reverse("identidade:mfa_email"), {"codigo": errado})
    assert resposta.status_code == 400
    assert TOTPDevice.objects.filter(user=usuario).exists()


def test_codigo_vencido_e_recusado(client, usuario, mailoutbox):
    from datetime import timedelta

    from django.utils import timezone

    _pedir(client)
    EmailDevice.objects.update(valid_until=timezone.now() - timedelta(seconds=1))
    resposta = client.post(reverse("identidade:mfa_email"), {"codigo": _codigo(mailoutbox)})
    assert resposta.status_code == 400


def test_reenvio_imediato_e_bloqueado(client, usuario, mailoutbox):
    _pedir(client)
    assert _pedir(client).status_code == 429
    assert len(mailoutbox) == 1


def test_desligado_sem_email_configurado(client, usuario, settings, mailoutbox):
    settings.MFA_EMAIL_ATIVO = False
    assert _pedir(client).status_code == 302
    assert not mailoutbox


@pytest.mark.parametrize("perfil", ["superuser", "staff", "admin_rede"])
def test_contas_de_maior_poder_nao_recuperam_por_email(client, cenario, mailoutbox, perfil):
    if perfil == "admin_rede":
        u = cenario.u.admin_a
    else:
        u = cenario.u.gestor_a1
        u.is_staff = True
        u.is_superuser = perfil == "superuser"
        u.save()
    TOTPDevice.objects.create(user=u, name="d", confirmed=True)
    logar(client, u, mfa=False)
    tela = client.get(reverse("identidade:mfa_verificar"))
    assert reverse("identidade:mfa_email") not in tela.content.decode()
    assert _pedir(client).status_code == 302
    codigo = client.post(reverse("identidade:mfa_email"), {"codigo": "123456"})
    assert codigo.status_code == 302
    assert not mailoutbox and TOTPDevice.objects.filter(user=u).exists()


def test_promovido_a_admin_depois_do_codigo_nao_remove(client, cenario, usuario, mailoutbox):
    _pedir(client)
    usuario.is_staff = True
    usuario.save()
    client.post(reverse("identidade:mfa_email"), {"codigo": _codigo(mailoutbox)})
    assert TOTPDevice.objects.filter(user=usuario).exists()


def test_gestor_continua_vendo_a_opcao(client, usuario):
    tela = client.get(reverse("identidade:mfa_verificar"))
    assert reverse("identidade:mfa_email") in tela.content.decode()


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência só no PostgreSQL")
def test_pedidos_simultaneos_enviam_um_unico_email(cenario, mailoutbox, monkeypatch):
    original = EmailDevice.generate_is_allowed

    def lenta(self):
        resultado = original(self)
        time.sleep(0.2)  # alarga a janela entre "pode enviar?" e o envio
        return resultado

    monkeypatch.setattr(EmailDevice, "generate_is_allowed", lenta)
    u = cenario.u.gestor_a1
    TOTPDevice.objects.create(user=u, name="d", confirmed=True)
    EmailDevice.objects.create(user=u, name="Recuperação por e-mail", confirmed=False)
    clientes = [Client() for _ in range(4)]
    for c in clientes:
        logar(c, u, mfa=False)
    barreira, saida = threading.Barrier(4), []

    def pedir(c):
        barreira.wait()
        try:
            saida.append(_pedir(c).status_code)
        finally:
            connection.close()

    fios = [threading.Thread(target=pedir, args=(c,)) for c in clientes]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert sorted(saida) == [200, 429, 429, 429] and len(mailoutbox) == 1
