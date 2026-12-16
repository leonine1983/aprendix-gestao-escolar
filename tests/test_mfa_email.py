"""Recuperação do MFA por código enviado ao e-mail."""

import re

import pytest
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
