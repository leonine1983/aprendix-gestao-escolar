"""Superusuário: acesso total, sempre auditado quando privilegiado (break-glass).

Decisão do responsável pelo projeto em 23/11/2026: o superusuário precisa poder
resolver problemas em qualquer escola. Contrapartida: todo acesso que só existe por
ser superusuário deixa rastro na auditoria.
"""

import json

import pytest
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.identidade.models import Usuario
from apps.instituicoes import policies
from apps.instituicoes.models import Papel, Vinculo
from tests.helpers import logar

pytestmark = pytest.mark.django_db


def _renomear(client, escola, nome="Nome pelo Superusuário"):
    return client.post(
        reverse("instituicoes:renomear", args=[escola.pk]),
        data=json.dumps({"nome": nome}),
        content_type="application/json",
    )


def _ids(resposta):
    return {e["id"] for e in resposta.json()["escolas"]}


# --- Acesso -----------------------------------------------------------------------------


def test_superusuario_ve_todas_as_escolas_de_todas_as_redes(client, cenario):
    logar(client, cenario.u.superuser)
    resposta = client.get(reverse("instituicoes:lista"))
    assert _ids(resposta) == {cenario.a1.pk, cenario.a2.pk, cenario.b1.pk}


@pytest.mark.parametrize("alvo", ["a1", "a2", "b1"])
def test_superusuario_consulta_qualquer_escola(client, cenario, alvo):
    logar(client, cenario.u.superuser)
    escola = getattr(cenario, alvo)
    resposta = client.get(reverse("instituicoes:detalhe", args=[escola.pk]))
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == escola.nome


def test_superusuario_altera_qualquer_escola(client, cenario):
    logar(client, cenario.u.superuser)
    assert _renomear(client, cenario.b1).status_code == 200
    cenario.b1.refresh_from_db()
    assert cenario.b1.nome == "Nome pelo Superusuário"


def test_superusuario_tem_todos_os_papeis(cenario):
    su = cenario.u.superuser
    su.is_verified = lambda: True  # fora de uma requisição, simula sessão com MFA verificado
    assert policies.papeis_na_escola(su, cenario.a1) == set(Papel.values)


# --- Auditoria do acesso privilegiado -----------------------------------------------------


def test_consulta_privilegiada_e_auditada(client, cenario):
    logar(client, cenario.u.superuser)
    client.get(reverse("instituicoes:detalhe", args=[cenario.b1.pk]))
    registro = RegistroAuditoria.objects.get(acao="escola.consultada")
    assert registro.usuario_id == cenario.u.superuser.pk
    assert registro.usuario_email == cenario.u.superuser.email
    assert registro.escola_id == cenario.b1.pk
    assert registro.contexto == {"acesso_privilegiado": True}


def test_alteracao_privilegiada_e_auditada_com_antes_e_depois(client, cenario):
    logar(client, cenario.u.superuser)
    nome_antigo = cenario.a2.nome
    _renomear(client, cenario.a2)
    registro = RegistroAuditoria.objects.get(acao="escola.renomeada")
    assert registro.usuario_id == cenario.u.superuser.pk
    assert registro.contexto == {"acesso_privilegiado": True}
    assert registro.antes == {"nome": nome_antigo}
    assert registro.depois == {"nome": "Nome pelo Superusuário"}


def test_cada_consulta_privilegiada_gera_um_registro(client, cenario):
    logar(client, cenario.u.superuser)
    for _ in range(3):
        client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk]))
    assert RegistroAuditoria.objects.filter(acao="escola.consultada").count() == 3


def test_acesso_comum_nao_e_marcado_como_privilegiado(client, cenario):
    logar(client, cenario.u.gestor_a1)
    client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk]))
    _renomear(client, cenario.a1)
    registro = RegistroAuditoria.objects.get(acao="escola.renomeada")
    assert registro.contexto == {}
    assert not RegistroAuditoria.objects.filter(acao="escola.consultada").exists()


def test_superusuario_com_vinculo_so_e_privilegiado_fora_dele(client, cenario):
    """Na escola em que tem vínculo comum o acesso não é privilegiado; nas outras é."""
    Vinculo.objects.create(
        usuario=cenario.u.superuser, papel=Papel.GESTOR, rede=cenario.rede_a, escola=cenario.a1
    )
    logar(client, cenario.u.superuser)
    client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk]))
    assert not RegistroAuditoria.objects.exists()
    client.get(reverse("instituicoes:detalhe", args=[cenario.a2.pk]))
    assert RegistroAuditoria.objects.filter(escola_id=cenario.a2.pk).count() == 1


def test_admin_de_rede_nao_e_privilegiado_na_propria_rede(client, cenario):
    logar(client, cenario.u.admin_a)
    client.get(reverse("instituicoes:detalhe", args=[cenario.a2.pk]))
    assert not RegistroAuditoria.objects.exists()


# --- O que NÃO dá acesso ---------------------------------------------------------------------


def test_staff_sem_superusuario_nao_acessa_dados_escolares(client, cenario):
    staff = Usuario.objects.create_user(email="staff@exemplo.invalid", is_staff=True)
    logar(client, staff)
    assert _ids(client.get(reverse("instituicoes:lista"))) == set()
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk])).status_code == 404
    assert _renomear(client, cenario.a1).status_code == 404


def test_superusuario_inativo_perde_o_acesso(client, cenario):
    logar(client, cenario.u.superuser)
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk])).status_code == 200
    cenario.u.superuser.is_active = False
    cenario.u.superuser.save()
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk])).status_code == 401


def test_revogar_superusuario_corta_o_acesso_na_hora(client, cenario):
    logar(client, cenario.u.superuser)
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.b1.pk])).status_code == 200
    cenario.u.superuser.is_superuser = False
    cenario.u.superuser.save()
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.b1.pk])).status_code == 404


def test_anonimo_continua_sem_acesso(client, cenario):
    assert client.get(reverse("instituicoes:lista")).status_code == 401


def test_politica_recusa_superusuario_inativo_diretamente(cenario):
    """A view já é protegida pela sessão do Django; aqui a política é testada sozinha."""
    cenario.u.superuser.is_verified = lambda: True  # isola o efeito de is_active
    cenario.u.superuser.is_active = False
    assert not policies.escolas_acessiveis(cenario.u.superuser).exists()
    assert policies.papeis_na_escola(cenario.u.superuser, cenario.a1) == set()
    assert policies.acesso_privilegiado(cenario.u.superuser, cenario.a1) is False
