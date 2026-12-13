"""Ativação de conta de aluno por link de uso único e tela do aluno no portal."""

import json
import re
from datetime import datetime, timedelta
from io import StringIO

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.estudantes.services import gerar_ativacao_aluno
from apps.identidade import ativacao
from tests.helpers import logar
from tests.test_aluno import _av, _esc_base, _fq, al, bo  # noqa: F401

pytestmark = pytest.mark.django_db
SENHA = "Uma-senha-Longa-e-Boa-9731"


def _caminho(al):  # noqa: F811
    return gerar_ativacao_aluno(al.u.gestor_a1, al.joao.pk)


def test_so_gestao_gera_o_link_e_nao_audita_o_token(al):  # noqa: F811
    caminho = _caminho(al)
    token = caminho.rstrip("/").split("/")[-1]
    r = RegistroAuditoria.objects.get(acao="estudante.ativacao_gerada")
    assert token not in json.dumps([r.contexto, r.depois, r.antes, r.entidade_id])
    for quem in (al.sec_a1, al.u.prof_a1):
        with pytest.raises(PermissionDenied):
            gerar_ativacao_aluno(quem, al.joao.pk)


def test_estudante_sem_conta_nao_gera_link(bo):  # noqa: F811
    with pytest.raises(ValidationError):
        gerar_ativacao_aluno(bo.u.gestor_a1, bo.joao.pk)


def test_link_define_a_senha_e_permite_entrar(al):  # noqa: F811
    c = Client()
    caminho = _caminho(al)
    assert c.get(caminho).status_code == 200
    r = c.post(caminho, {"new_password1": SENHA, "new_password2": SENHA})
    assert r.status_code == 302 and r.url == reverse("identidade:entrar")
    al.conta_joao.refresh_from_db()
    assert al.conta_joao.check_password(SENHA)
    assert RegistroAuditoria.objects.filter(acao="conta.senha_definida").count() == 1
    assert c.login(username=al.conta_joao.email, password=SENHA)


def test_link_e_de_uso_unico(al):  # noqa: F811
    c = Client()
    caminho = _caminho(al)
    c.post(caminho, {"new_password1": SENHA, "new_password2": SENHA})
    assert c.get(caminho).status_code == 400
    r = c.post(caminho, {"new_password1": SENHA + "x", "new_password2": SENHA + "x"})
    assert r.status_code == 400
    al.conta_joao.refresh_from_db()
    assert al.conta_joao.check_password(SENHA)


def test_link_vence_em_72_horas(al, monkeypatch):  # noqa: F811
    inicio = datetime.now() + timedelta(seconds=5)
    monkeypatch.setattr(ativacao.gerador, "_now", lambda: inicio)
    caminho = _caminho(al)
    monkeypatch.setattr(ativacao.gerador, "_now", lambda: inicio + timedelta(hours=71))
    assert Client().get(caminho).status_code == 200
    monkeypatch.setattr(ativacao.gerador, "_now", lambda: inicio + timedelta(hours=73))
    assert Client().get(caminho).status_code == 400


def test_senha_fraca_ou_diferente_e_recusada_sem_gravar(al):  # noqa: F811
    c = Client()
    caminho = _caminho(al)
    for a, b in (("12345678", "12345678"), ("curta", "curta"), (SENHA, SENHA + "!")):
        r = c.post(caminho, {"new_password1": a, "new_password2": b})
        assert r.status_code == 400 and r.templates[0].name == "identidade/ativar.html"
    al.conta_joao.refresh_from_db()
    assert not al.conta_joao.has_usable_password()


def test_link_adulterado_trocado_ou_de_conta_inativa(al):  # noqa: F811
    caminho = _caminho(al)
    uid, token = caminho.rstrip("/").split("/")[-2:]
    c = Client()
    ruins = [
        reverse("identidade:ativar", args=[uid, token[:-1] + ("a" if token[-1] != "a" else "b")]),
        reverse("identidade:ativar", args=["!!!", token]),
        reverse("identidade:ativar", args=[uid, "x"]),
    ]
    outro = ativacao.caminho_de_ativacao(al.conta_maria).rstrip("/").split("/")[-2]
    ruins.append(reverse("identidade:ativar", args=[outro, token]))  # token de A com uid de B
    for u in ruins:
        assert c.get(u).status_code == 400
    al.conta_joao.is_active = False
    al.conta_joao.save()
    assert c.get(caminho).status_code == 400


def test_resposta_invalida_nao_revela_o_motivo(al):  # noqa: F811
    c = Client()
    a = c.get(reverse("identidade:ativar", args=["!!!", "x"])).content
    b = c.get(reverse("identidade:ativar", args=["MQ", "abc-def"])).content
    assert re.sub(rb"csrf\S+", b"", a) == re.sub(rb"csrf\S+", b"", b)


def test_post_sem_csrf_e_recusado(al):  # noqa: F811
    c = Client(enforce_csrf_checks=True)
    r = c.post(_caminho(al), {"new_password1": SENHA, "new_password2": SENHA})
    assert r.status_code == 403


def test_token_de_ativacao_nao_vale_como_outro_token(al):  # noqa: F811
    from django.contrib.auth.tokens import default_token_generator

    assert not ativacao.gerador.check_token(
        al.conta_joao, default_token_generator.make_token(al.conta_joao)
    )


def test_comando_gera_caminho_e_recusa_quem_nao_pode(al):  # noqa: F811
    saida = StringIO()
    call_command(
        "gerar_ativacao_aluno",
        estudante=al.joao.pk,
        gestor=al.u.gestor_a1.email,
        stdout=saida,
    )
    assert "/conta/ativar/" in saida.getvalue()
    r = RegistroAuditoria.objects.get(acao="estudante.ativacao_gerada")
    assert r.contexto["via"] == "comando"
    for gestor in (al.sec_a1.email, "naoexiste@exemplo.invalid"):
        with pytest.raises(CommandError):
            call_command("gerar_ativacao_aluno", estudante=al.joao.pk, gestor=gestor)


# --- Portal do aluno ----------------------------------------------------------------------


def _entrar(usuario):
    return logar(Client(), usuario)


def test_painel_do_aluno_lista_so_a_propria_matricula(al):  # noqa: F811
    r = _entrar(al.conta_joao).get(reverse("portal:painel"))
    html = r.content.decode()
    assert reverse("portal:boletim_aluno", args=[al.m_joao.pk]) in html
    assert reverse("portal:boletim_aluno", args=[al.m_maria.pk]) not in html
    assert "Procure a secretaria" not in html


def test_boletim_web_do_aluno_e_isolado(al):  # noqa: F811
    c = _entrar(al.conta_joao)
    assert c.get(reverse("portal:boletim_aluno", args=[al.m_joao.pk])).status_code == 200
    assert c.get(reverse("portal:boletim_aluno", args=[al.m_maria.pk])).status_code == 404
    for quem in (al.u.prof_a1, al.u.gestor_a1, al.mae):
        assert (
            _entrar(quem).get(reverse("portal:boletim_aluno", args=[al.m_joao.pk])).status_code
            == 404
        )
    assert Client().get(reverse("portal:boletim_aluno", args=[al.m_joao.pk])).status_code == 302
