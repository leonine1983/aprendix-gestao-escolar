"""Tela de parecer e desenvolvimento: acesso, CSRF, tudo-ou-nada, XSS e travas."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import ParecerDescritivo, RegistroDesenvolvimento
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import modelo_parecer

pytestmark = pytest.mark.django_db

CAMPO = "eu_outro_nos"


@pytest.fixture
def pp(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    modelo_parecer(x)
    return x


def url(pp):
    return reverse("portal:parecer", args=[pp.m_joao.pk])


def corpo(pp, parecer="O estudante participa bem.", campo="Brinca com os colegas."):
    return {"periodo": pp.p1.pk, "parecer": parecer, f"campo_{CAMPO}": campo}


def test_acesso(client, pp):
    assert client.get(url(pp)).status_code == 302
    for quem, esperado in [
        (pp.prof2, 404),  # professor sem relação com a turma
        (pp.u.gestor_b1, 404),
        (pp.gestor_a2, 404),
    ]:
        logar(client, quem)
        assert client.get(url(pp)).status_code == esperado, quem
    assert client.get(reverse("portal:parecer", args=[999999])).status_code == 404


def test_equipe_abre_a_tela(client, pp):
    for quem in (pp.u.prof_a1, pp.sec_a1, pp.u.gestor_a1):
        logar(client, quem)
        r = client.get(url(pp), {"periodo": pp.p1.pk})
        assert r.status_code == 200 and "Parecer geral" in r.content.decode()


def test_salva_e_recarrega(client, pp):
    logar(client, pp.u.prof_a1)
    r = client.post(url(pp), corpo(pp))
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert ParecerDescritivo.objects.get().texto == "O estudante participa bem."
    assert RegistroDesenvolvimento.objects.get().campo == CAMPO
    html = client.get(r["Location"]).content.decode()
    assert "Registros salvos." in html and "O estudante participa bem." in html


def test_em_branco_nao_altera_o_que_existe(client, pp):
    logar(client, pp.u.prof_a1)
    client.post(url(pp), corpo(pp))
    assert client.post(url(pp), corpo(pp, parecer="", campo="")).status_code == 302
    assert ParecerDescritivo.objects.get().texto == "O estudante participa bem."


def test_tudo_ou_nada_e_preserva_digitado(client, pp):
    logar(client, pp.u.prof_a1)
    r = client.post(url(pp), corpo(pp, campo="x" * 2001))
    html = r.content.decode()
    assert r.status_code == 200 and 'role="alert"' in html and "O estudante participa bem." in html
    assert not ParecerDescritivo.objects.exists()  # o parecer válido também foi desfeito


def test_texto_e_escapado_na_tela(client, pp):
    logar(client, pp.u.prof_a1)
    client.post(url(pp), corpo(pp, parecer="</textarea><script>alert(1)</script>"))
    html = client.get(url(pp), {"periodo": pp.p1.pk}).content.decode()
    assert "<script>alert" not in html and "&lt;script&gt;" in html


def test_periodo_fechado_e_turma_sem_modelo(client, pp):
    logar(client, pp.u.prof_a1)
    fechar_periodo(pp.u.gestor_a1, pp.t_a1.pk, pp.p1.pk, permitir_pendencias=True)
    r = client.post(url(pp), corpo(pp))
    assert r.status_code == 200 and "fechado" in r.content.decode()
    assert not ParecerDescritivo.objects.exists()


def test_turma_sem_parecer_recusa(client, _av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    logar(client, x.u.prof_a1)
    r = client.post(
        reverse("portal:parecer", args=[x.m_joao.pk]),
        {"periodo": x.p1.pk, "parecer": "texto"},
    )
    assert r.status_code == 200 and "não usa parecer" in r.content.decode()


def test_csrf_metodo_e_periodo_invalido(pp):
    c = Client(enforce_csrf_checks=True)
    logar(c, pp.u.prof_a1)
    assert c.post(url(pp), corpo(pp)).status_code == 403
    cliente = Client()
    logar(cliente, pp.u.prof_a1)
    assert cliente.put(url(pp)).status_code == 405
    r = cliente.get(url(pp), {"periodo": "lixo"})
    assert r.status_code == 200 and "Escolha um período" in r.content.decode()
    assert cliente.post(url(pp), {"periodo": "lixo", "parecer": "x"}).status_code == 200
    assert not ParecerDescritivo.objects.exists()


def test_auditoria_nao_guarda_o_texto(client, pp):
    logar(client, pp.u.prof_a1)
    client.post(url(pp), corpo(pp, parecer="Texto muito sigiloso do parecer."))
    tudo = str(list(RegistroAuditoria.objects.values_list("antes", "depois", "contexto")))
    assert "sigiloso" not in tudo
