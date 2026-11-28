"""Tela de conceitos e habilidades: acesso, CSRF, tudo-ou-nada, escala do modelo e travas."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import ConceitoLancado
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import NIVEIS, conceitos

pytestmark = pytest.mark.django_db


@pytest.fixture
def pc(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.modelo, x.niv = conceitos(x)  # conceito em Matemática
    return x


def url(pc, grade=None):
    return reverse("portal:conceitos", args=[(grade or pc.g_mat).pk])


def corpo(pc, joao="D", maria="E", **extra):
    return {
        "periodo": pc.p1.pk,
        f"c_{pc.m_joao.pk}": pc.niv[joao].pk if joao else "",
        f"c_{pc.m_maria.pk}": pc.niv[maria].pk if maria else "",
        **extra,
    }


def test_acesso(client, pc):
    assert client.get(url(pc)).status_code == 302
    logar(client, pc.prof2)
    assert client.get(url(pc)).status_code == 403
    logar(client, pc.u.gestor_b1)
    assert client.get(url(pc)).status_code == 404
    logar(client, pc.gestor_a2)
    assert client.get(url(pc)).status_code == 404


def test_tela_mostra_niveis_da_escala(client, pc):
    logar(client, pc.u.prof_a1)
    html = client.get(url(pc), {"periodo": pc.p1.pk}).content.decode()
    assert "Desenvolvido" in html and "Em desenvolvimento" in html and "csrfmiddlewaretoken" in html


def test_salva_e_recarrega_com_selecao(client, pc):
    logar(client, pc.u.prof_a1)
    r = client.post(url(pc), corpo(pc))
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert ConceitoLancado.objects.get(matricula=pc.m_maria).nivel.sigla == "E"
    html = client.get(r["Location"]).content.decode()
    assert "Lançamentos salvos." in html and f'value="{pc.niv["E"].pk}" selected' in html
    client.post(url(pc), corpo(pc, maria="N"))
    assert ConceitoLancado.objects.get(matricula=pc.m_maria).nivel.sigla == "N"


def test_vazio_e_ignorado_e_nivel_de_outra_escala_recusa_tudo(client, pc):
    logar(client, pc.u.prof_a1)
    assert client.post(url(pc), corpo(pc, maria=None)).status_code == 302
    assert ConceitoLancado.objects.count() == 1
    from apps.avaliacao.configuracao import criar_escala

    outra = criar_escala(pc.u.admin_a, pc.rede_a.pk, "Outra", "conceito", NIVEIS)
    dados = corpo(pc, joao="N")
    dados[f"c_{pc.m_maria.pk}"] = outra.niveis.first().pk
    r = client.post(url(pc), dados)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert ConceitoLancado.objects.get(matricula=pc.m_joao).nivel.sigla == "D"  # nada mudou


def test_periodo_fechado(client, pc):
    logar(client, pc.u.prof_a1)
    fechar_periodo(pc.u.gestor_a1, pc.t_a1.pk, pc.p1.pk, permitir_pendencias=True)
    r = client.post(url(pc), corpo(pc))
    assert r.status_code == 200 and "fechado" in r.content.decode()
    assert not ConceitoLancado.objects.exists()


def test_disciplina_sem_modelo_de_conceito(client, pc):
    pc.g_por.professor = pc.u.prof_a1
    pc.g_por.save()
    logar(client, pc.u.prof_a1)
    r = client.get(url(pc, pc.g_por))
    assert "não usa conceitos" in r.content.decode() and "<select" not in r.content.decode()
    assert client.post(url(pc, pc.g_por), corpo(pc)).status_code == 200
    assert not ConceitoLancado.objects.exists()


def test_habilidades_exigem_descritor_e_usam_a_url_codificada(client, _av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.g_por.professor = x.u.prof_a1
    x.g_por.save()
    _, niv = conceitos(x, "habilidades", disciplina=x.por)
    logar(client, x.u.prof_a1)
    u = reverse("portal:conceitos", args=[x.g_por.pk])
    dados = {"periodo": x.p1.pk, f"c_{x.m_joao.pk}": niv["D"].pk}
    r = client.post(u, dados)
    assert r.status_code == 200 and "habilidade" in r.content.decode().lower()
    assert not ConceitoLancado.objects.exists()
    r = client.post(u, {**dados, "descritor": "Lê & escreve <b>o nome</b>"})
    assert r.status_code == 302 and "descritor=L%C3%AA+%26+escreve" in r["Location"]
    assert ConceitoLancado.objects.get().descritor == "Lê & escreve <b>o nome</b>"
    html = client.get(r["Location"]).content.decode()
    assert "&lt;b&gt;o nome" in html and "<b>o nome</b>" not in html
    assert f'value="{niv["D"].pk}" selected' in html


def test_csrf_metodo_e_periodo_invalido(pc):
    c = Client(enforce_csrf_checks=True)
    logar(c, pc.u.prof_a1)
    assert c.post(url(pc), corpo(pc)).status_code == 403
    cl = Client()
    logar(cl, pc.u.prof_a1)
    assert cl.put(url(pc)).status_code == 405
    assert cl.get(url(pc), {"periodo": "lixo"}).status_code == 200
    assert cl.post(url(pc), {"periodo": "lixo"}).status_code == 200
    assert not ConceitoLancado.objects.exists()
