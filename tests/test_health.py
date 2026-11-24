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


@pytest.mark.django_db
def test_banco_postgresql_usa_utf8():
    """Nomes brasileiros têm acento; um banco fora de UTF-8 quebra ao gravar dados reais."""
    from django.db import connection

    if connection.vendor != "postgresql":
        pytest.skip("só vale para PostgreSQL")
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_encoding")
        assert cursor.fetchone()[0] == "UTF8"
