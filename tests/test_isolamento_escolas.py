"""IDOR/BOLA, escalada de privilégio e vínculo vencido nas escolas.

Contrato: sem vínculo vigente, 404 (sem revelar existência); com vínculo mas papel
insuficiente, 403; sem autenticação, 401.
"""

import json
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from apps.instituicoes.models import Escola, Papel, Vinculo

pytestmark = pytest.mark.django_db


def _ids(resposta):
    return {e["id"] for e in resposta.json()["escolas"]}


def _renomear(client, escola, nome="Novo Nome"):
    return client.post(
        reverse("instituicoes:renomear", args=[escola.pk]),
        data=json.dumps({"nome": nome}),
        content_type="application/json",
    )


# --- Sem autenticação -----------------------------------------------------------------


def test_anonimo_recebe_401_em_todos_os_endpoints(client, cenario):
    assert client.get(reverse("instituicoes:lista")).status_code == 401
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk])).status_code == 401
    assert _renomear(client, cenario.a1).status_code == 401


# --- Listagem: só o que o vínculo permite -------------------------------------------------


@pytest.mark.parametrize(
    ("usuario", "esperado"),
    [
        ("gestor_a1", {"a1"}),
        ("prof_a1", {"a1"}),
        ("admin_a", {"a1", "a2"}),
        ("gestor_b1", {"b1"}),
        ("sem_vinculo", set()),
        ("superuser", set()),  # is_superuser não concede acesso a dados escolares
    ],
)
def test_lista_respeita_o_escopo(client, cenario, usuario, esperado):
    client.force_login(getattr(cenario.u, usuario))
    resposta = client.get(reverse("instituicoes:lista"))
    assert resposta.status_code == 200
    assert _ids(resposta) == {getattr(cenario, nome).pk for nome in esperado}


# --- IDOR/BOLA no detalhe -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("usuario", "alvo"),
    [
        ("gestor_a1", "a2"),  # mesma rede, outra escola
        ("gestor_a1", "b1"),  # outra rede
        ("prof_a1", "a2"),
        ("gestor_b1", "a1"),
        ("sem_vinculo", "a1"),
        ("superuser", "a1"),
    ],
)
def test_detalhe_fora_do_escopo_da_404(client, cenario, usuario, alvo):
    client.force_login(getattr(cenario.u, usuario))
    resposta = client.get(reverse("instituicoes:detalhe", args=[getattr(cenario, alvo).pk]))
    assert resposta.status_code == 404


def test_404_nao_revela_se_a_escola_existe(client, cenario):
    """Escola de outra rede e id inexistente devem ser indistinguíveis."""
    client.force_login(cenario.u.gestor_a1)
    existente_alheia = client.get(reverse("instituicoes:detalhe", args=[cenario.b1.pk]))
    inexistente = client.get(reverse("instituicoes:detalhe", args=[999_999]))
    assert existente_alheia.status_code == inexistente.status_code == 404
    assert existente_alheia.content == inexistente.content


def test_detalhe_dentro_do_escopo_funciona(client, cenario):
    client.force_login(cenario.u.admin_a)
    resposta = client.get(reverse("instituicoes:detalhe", args=[cenario.a2.pk]))
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Escola A2"


# --- Vínculo vencido, futuro, inativo, usuário inativo -------------------------------------


@pytest.mark.parametrize(
    "campos",
    [
        lambda hoje: {"ativo": False},
        lambda hoje: {"inicio": hoje - timedelta(days=10), "fim": hoje - timedelta(days=1)},
        lambda hoje: {"inicio": hoje + timedelta(days=1)},
    ],
    ids=["desativado", "encerrado", "ainda-nao-iniciado"],
)
def test_vinculo_sem_vigencia_nao_da_acesso(client, cenario, campos):
    # As datas são calculadas dentro do teste, não na importação do módulo.
    Vinculo.objects.filter(usuario=cenario.u.gestor_a1).update(**campos(timezone.localdate()))
    client.force_login(cenario.u.gestor_a1)
    assert _ids(client.get(reverse("instituicoes:lista"))) == set()
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk])).status_code == 404


def test_usuario_inativo_perde_acesso_mesmo_com_vinculo(client, cenario):
    client.force_login(cenario.u.gestor_a1)
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk])).status_code == 200
    cenario.u.gestor_a1.is_active = False
    cenario.u.gestor_a1.save()
    # Django invalida a sessão de usuário inativo: volta a ser anônimo.
    assert client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk])).status_code == 401


# --- Escalada de privilégio ao alterar -------------------------------------------------------


def test_professor_nao_pode_renomear_e_nada_muda(client, cenario):
    client.force_login(cenario.u.prof_a1)
    resposta = _renomear(client, cenario.a1)
    assert resposta.status_code == 403
    cenario.a1.refresh_from_db()
    assert cenario.a1.nome == "Escola A1"
    assert not RegistroAuditoria.objects.exists()


@pytest.mark.parametrize(
    ("usuario", "alvo"), [("gestor_a1", "a2"), ("gestor_a1", "b1"), ("gestor_b1", "a1")]
)
def test_renomear_escola_alheia_da_404_e_nada_muda(client, cenario, usuario, alvo):
    client.force_login(getattr(cenario.u, usuario))
    escola = getattr(cenario, alvo)
    nome_original = escola.nome
    assert _renomear(client, escola).status_code == 404
    escola.refresh_from_db()
    assert escola.nome == nome_original
    assert not RegistroAuditoria.objects.exists()


@pytest.mark.parametrize(("usuario", "alvo"), [("gestor_a1", "a1"), ("admin_a", "a2")])
def test_gestor_e_admin_renomeiam_com_auditoria(client, cenario, usuario, alvo):
    client.force_login(getattr(cenario.u, usuario))
    escola = getattr(cenario, alvo)
    nome_antigo = escola.nome
    resposta = _renomear(client, escola, "  Nome Atualizado  ")
    assert resposta.status_code == 200
    escola.refresh_from_db()
    assert escola.nome == "Nome Atualizado"

    registro = RegistroAuditoria.objects.get()
    assert registro.acao == "escola.renomeada"
    assert registro.usuario_id == getattr(cenario.u, usuario).pk
    assert registro.usuario_email == getattr(cenario.u, usuario).email
    assert registro.escola_id == escola.pk
    assert registro.antes == {"nome": nome_antigo}
    assert registro.depois == {"nome": "Nome Atualizado"}


@pytest.mark.parametrize(
    "corpo",
    ['{"nome": ""}', '{"nome": "   "}', "[]", "{}", '{"nome": null}'],
    ids=["vazio", "so-espacos", "lista-em-vez-de-objeto", "sem-campo", "nulo"],
)
def test_nome_invalido_da_400(client, cenario, corpo):
    client.force_login(cenario.u.gestor_a1)
    resposta = client.post(
        reverse("instituicoes:renomear", args=[cenario.a1.pk]),
        data=corpo,
        content_type="application/json",
    )
    assert resposta.status_code == 400


def test_json_malformado_da_400(client, cenario):
    client.force_login(cenario.u.gestor_a1)
    resposta = client.post(
        reverse("instituicoes:renomear", args=[cenario.a1.pk]),
        data="{isto não é json",
        content_type="application/json",
    )
    assert resposta.status_code == 400


def test_nome_longo_demais_da_400(client, cenario):
    client.force_login(cenario.u.gestor_a1)
    assert _renomear(client, cenario.a1, "x" * 201).status_code == 400


def test_renomear_exige_post(client, cenario):
    client.force_login(cenario.u.gestor_a1)
    resposta = client.get(reverse("instituicoes:renomear", args=[cenario.a1.pk]))
    assert resposta.status_code == 405


def test_csrf_e_exigido_ao_alterar(cenario):
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(cenario.u.gestor_a1)
    assert _renomear(cliente, cenario.a1).status_code == 403
    cenario.a1.refresh_from_db()
    assert cenario.a1.nome == "Escola A1"


def test_xss_no_nome_e_devolvido_como_json_nao_como_html(client, cenario):
    client.force_login(cenario.u.gestor_a1)
    carga = "<script>alert(1)</script>"
    resposta = _renomear(client, cenario.a1, carga)
    assert resposta.status_code == 200
    assert resposta["Content-Type"].startswith("application/json")
    assert resposta["X-Content-Type-Options"] == "nosniff"


# --- Restrições do banco nos vínculos -------------------------------------------------------


def test_professor_sem_escola_e_barrado(cenario):
    with pytest.raises(IntegrityError), transaction.atomic():
        Vinculo.objects.create(
            usuario=cenario.u.sem_vinculo, papel=Papel.PROFESSOR, rede=cenario.rede_a
        )


def test_admin_de_rede_com_escola_e_barrado(cenario):
    with pytest.raises(IntegrityError), transaction.atomic():
        Vinculo.objects.create(
            usuario=cenario.u.sem_vinculo,
            papel=Papel.ADMIN_REDE,
            rede=cenario.rede_a,
            escola=cenario.a1,
        )


def test_vinculo_com_escola_de_outra_rede_e_barrado(cenario):
    with pytest.raises(ValidationError):
        Vinculo.objects.create(
            usuario=cenario.u.sem_vinculo,
            papel=Papel.GESTOR,
            rede=cenario.rede_a,
            escola=cenario.b1,
        )


def test_vinculo_ativo_duplicado_e_barrado(cenario):
    with pytest.raises(IntegrityError), transaction.atomic():
        Vinculo.objects.create(
            usuario=cenario.u.gestor_a1, papel=Papel.GESTOR, rede=cenario.rede_a, escola=cenario.a1
        )


def test_admin_de_rede_ativo_duplicado_e_barrado(cenario):
    with pytest.raises(IntegrityError), transaction.atomic():
        Vinculo.objects.create(
            usuario=cenario.u.admin_a, papel=Papel.ADMIN_REDE, rede=cenario.rede_a
        )


def test_fim_antes_do_inicio_e_barrado(cenario):
    with pytest.raises(IntegrityError), transaction.atomic():
        Vinculo.objects.create(
            usuario=cenario.u.sem_vinculo,
            papel=Papel.PROFESSOR,
            rede=cenario.rede_a,
            escola=cenario.a2,
            inicio=cenario.hoje,
            fim=cenario.hoje - timedelta(days=1),
        )


def test_codigo_inep_unico_na_rede(cenario):
    Escola.objects.create(rede=cenario.rede_a, nome="Com INEP 1", codigo_inep="12345678")
    with pytest.raises(IntegrityError), transaction.atomic():
        Escola.objects.create(rede=cenario.rede_a, nome="Com INEP 2", codigo_inep="12345678")
    # Em outra rede o mesmo código é permitido; vazio pode repetir.
    Escola.objects.create(rede=cenario.rede_b, nome="Com INEP 3", codigo_inep="12345678")
    Escola.objects.create(rede=cenario.rede_a, nome="Sem INEP 1")
    Escola.objects.create(rede=cenario.rede_a, nome="Sem INEP 2")
