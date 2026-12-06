"""Telas do Aprendix IA: pedir, revisar e ligar/desligar pela rede."""

import pytest
from django.test import Client
from django.urls import reverse

from apps.ia import services
from apps.ia.models import ConfiguracaoIA, Sugestao
from tests.helpers import logar
from tests.test_ia import (  # noqa: F401
    PEDIDO,
    Espiao,
    _esc_base,  # noqa: F401
    espiao,
    ia,
)

pytestmark = pytest.mark.django_db


def url(e):
    return reverse("portal:ia", args=[e.a1.pk])


def entrar(usuario):
    return logar(Client(), usuario)


def test_professor_ve_tres_tipos_e_gestor_quatro(ia):  # noqa: F811
    prof = entrar(ia.u.prof_a1).get(url(ia)).content.decode()
    assert "Rascunho de planejamento" in prof and "Resumo dos indicadores" not in prof
    assert "nunca coloque nome de estudante" in prof.lower()
    gestor = entrar(ia.u.gestor_a1).get(url(ia)).content.decode()
    assert "Resumo dos indicadores" in gestor


def test_rede_desligada_mostra_aviso_sem_formulario_e_post_e_403(ia):  # noqa: F811
    ConfiguracaoIA.objects.update(habilitada=False)
    c = entrar(ia.u.prof_a1)
    html = c.get(url(ia)).content.decode()
    assert "não está habilitada" in html and 'name="pedido"' not in html
    r = c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    assert r.status_code == 403 and not Sugestao.objects.exists()


def test_acesso_login_papel_e_escopo(ia):  # noqa: F811
    assert Client().get(url(ia)).status_code == 302
    assert entrar(ia.sec_a1).get(url(ia)).status_code == 403
    assert entrar(ia.gestor_a2).get(url(ia)).status_code == 404
    assert entrar(ia.u.gestor_b1).get(url(ia)).status_code == 404
    painel = entrar(ia.sec_a1).get(reverse("portal:painel")).content.decode()
    assert url(ia) not in painel


def test_pedir_revisar_e_ver_o_texto_final(ia, espiao):  # noqa: F811
    c = entrar(ia.u.prof_a1)
    r = c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    assert r.status_code == 302 and r["Location"].endswith("?salvo=1")
    html = c.get(url(ia)).content.decode()
    assert "Aguardando revisão" in html and "Rascunho gerado." in html
    s = Sugestao.objects.get()
    r = c.post(url(ia), {"acao": "editar", "sugestao": s.pk, "texto_final": "Versão da professora"})
    assert r.status_code == 302
    html = c.get(url(ia)).content.decode()
    assert "Aceita com edição" in html and "Versão da professora" in html
    assert 'name="acao" value="aceitar"' not in html  # já revisada: sem botões


def test_rejeitar_pelo_formulario(ia, espiao):  # noqa: F811
    c = entrar(ia.u.prof_a1)
    c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    s = Sugestao.objects.get()
    c.post(url(ia), {"acao": "rejeitar", "sugestao": s.pk})
    s.refresh_from_db()
    assert s.estado == "rejeitada" and s.texto_final == ""


def test_texto_gerado_e_escapado(ia, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        services,
        "provedor_configurado",
        lambda: Espiao('<script>alert("x")</script> <b>negrito</b>'),
    )
    c = entrar(ia.u.prof_a1)
    c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    html = c.get(url(ia)).content.decode()
    assert "<script>alert" not in html and "&lt;script&gt;" in html and "<b>negrito" not in html
    s = Sugestao.objects.get()
    c.post(url(ia), {"acao": "aceitar", "sugestao": s.pk})
    html = c.get(url(ia)).content.decode()
    assert "<script>alert" not in html and "&lt;script&gt;" in html


def test_erro_de_regra_aparece_na_tela_e_mantem_o_que_foi_digitado(ia, espiao):  # noqa: F811
    c = entrar(ia.u.prof_a1)
    pedido = "Atividade para João Fictício"
    r = c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": pedido})
    html = r.content.decode()
    assert r.status_code == 200 and "dado pessoal" in html and pedido in html
    assert 'role="alert"' in html and not Sugestao.objects.exists()
    r = c.post(url(ia), {"acao": "apagar"})
    assert "Ação desconhecida" in r.content.decode()


def test_falha_do_provedor_aparece_como_erro_amigavel(ia, monkeypatch):  # noqa: F811
    monkeypatch.setattr(services, "provedor_configurado", lambda: Espiao(falha=RuntimeError("x")))
    c = entrar(ia.u.prof_a1)
    r = c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    assert r.status_code == 200 and "não respondeu" in r.content.decode()
    assert "Tente de novo" in c.get(url(ia)).content.decode()


def test_limite_diario_na_tela(ia, espiao):  # noqa: F811
    c = entrar(ia.u.prof_a1)
    for _ in range(3):
        c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    r = c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    assert "Limite diário" in r.content.decode() and Sugestao.objects.count() == 3


def test_nao_revisa_rascunho_de_outra_pessoa_pela_tela(ia, espiao):  # noqa: F811
    entrar(ia.u.prof_a1).post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    s = Sugestao.objects.get()
    r = entrar(ia.u.gestor_a1).post(url(ia), {"acao": "aceitar", "sugestao": s.pk})
    assert r.status_code == 404
    s.refresh_from_db()
    assert s.estado == "pendente"
    html = entrar(ia.u.gestor_a1).get(url(ia)).content.decode()
    assert "Rascunho gerado." not in html  # a lista mostra só os meus


def test_post_exige_csrf(ia, espiao):  # noqa: F811
    c = Client(enforce_csrf_checks=True)
    logar(c, ia.u.prof_a1)
    r = c.post(url(ia), {"acao": "solicitar", "tipo": "atividade", "pedido": PEDIDO})
    assert r.status_code == 403 and not Sugestao.objects.exists()


def test_painel_mostra_o_atalho_so_com_ia_ligada(ia):  # noqa: F811
    painel = reverse("portal:painel")
    assert url(ia) in entrar(ia.u.prof_a1).get(painel).content.decode()
    ConfiguracaoIA.objects.update(habilitada=False)
    assert url(ia) not in entrar(ia.u.prof_a1).get(painel).content.decode()


# ---------- tela da rede ----------


def test_admin_da_rede_liga_e_desliga(_esc_base):  # noqa: F811
    e = _esc_base
    u = reverse("portal:ia_rede", args=[e.rede_a.pk])
    c = entrar(e.u.admin_a)
    assert "Habilitar o Aprendix IA" in c.get(u).content.decode()
    assert (
        reverse("portal:ia_rede", args=[e.rede_a.pk])
        in c.get(reverse("portal:painel")).content.decode()
    )
    r = c.post(u, {"habilitada": "on", "limite_diario": "9"})
    assert r.status_code == 302
    conf = ConfiguracaoIA.objects.get()
    assert conf.habilitada and conf.limite_diario_por_usuario == 9
    c.post(u, {"limite_diario": "9"})  # caixa desmarcada = desliga
    assert not ConfiguracaoIA.objects.get().habilitada


def test_tela_da_rede_valida_limite_e_exige_admin(_esc_base):  # noqa: F811
    e = _esc_base
    u = reverse("portal:ia_rede", args=[e.rede_a.pk])
    c = entrar(e.u.admin_a)
    for ruim in ("abc", "0", "501"):
        r = c.post(u, {"habilitada": "on", "limite_diario": ruim})
        assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not ConfiguracaoIA.objects.exists()
    assert entrar(e.u.gestor_a1).get(u).status_code == 403  # tem vínculo na rede, não é admin
    assert entrar(e.u.gestor_b1).get(u).status_code == 404  # outra rede
    assert Client().get(u).status_code == 302
    csrf = Client(enforce_csrf_checks=True)
    logar(csrf, e.u.admin_a)
    assert csrf.post(u, {"habilitada": "on"}).status_code == 403
