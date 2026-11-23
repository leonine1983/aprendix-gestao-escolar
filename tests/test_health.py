import pytest
from django.urls import reverse


def test_saude_vivo(client):
    resposta = client.get(reverse("saude-vivo"))
    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok"}


@pytest.mark.django_db
def test_saude_pronto_com_banco(client):
    resposta = client.get(reverse("saude-pronto"))
    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok"}


def test_saude_nao_aceita_post(client):
    assert client.post(reverse("saude-vivo")).status_code == 405
