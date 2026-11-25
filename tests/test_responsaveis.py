"""Responsáveis: vínculo com estudante, conta de acesso e escopo."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.services import matricular
from apps.responsaveis import policies as pol
from apps.responsaveis.models import Responsavel, VinculoResponsavel
from apps.responsaveis.services import associar_conta, encerrar_vinculo, vincular_responsavel
from tests.helpers import verificar
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def rp(_esc_base):  # noqa: F811
    r = SimpleNamespace(**vars(_esc_base))
    r.conta = Usuario.objects.create_user(email="mae.joao@exemplo.invalid")
    r.conta2 = Usuario.objects.create_user(email="pai.maria@exemplo.invalid")
    return r


def vinc(rp, quem=None, estudante=None, nome="Mãe Fictícia", parentesco="mae"):
    return vincular_responsavel(quem or rp.sec_a1, (estudante or rp.joao).pk, nome, parentesco)


# --- Vínculo ---------------------------------------------------------------------------------


@pytest.mark.parametrize("quem", ["sec_a1", "gestor_a1", "admin_a"])
def test_administracao_vincula(rp, quem):
    usuario = rp.sec_a1 if quem == "sec_a1" else getattr(rp.u, quem)
    v = vinc(rp, usuario)
    assert v.responsavel.conta is None
    assert v.responsavel.rede_id == rp.rede_a.pk


def test_professor_nao_vincula_e_fora_do_escopo_e_404(rp):
    with pytest.raises(PermissionDenied):
        vinc(rp, rp.u.prof_a1)
    for quem in (rp.gestor_a2, verificar(rp.u.gestor_b1), verificar(rp.u.sem_vinculo)):
        with pytest.raises(Http404):
            vinc(rp, quem)
    assert not Responsavel.objects.exists()


def test_validacao_de_nome_e_parentesco(rp):
    for nome, par in [("", "mae"), ("x" * 201, "mae"), ("Ok", "primo"), ("Ok", None)]:
        with pytest.raises(ValidationError):
            vinc(rp, nome=nome, parentesco=par)
    assert not Responsavel.objects.exists()


def test_estudante_hostil_e_404(rp):
    for valor in ("abc", None, 999999):
        with pytest.raises(Http404):
            vincular_responsavel(rp.sec_a1, valor, "Ok", "mae")


def test_secretaria_da_escola_da_matricula_tambem_vincula(rp):
    """Estudante cadastrado em A1 e matriculado em A2: gestor de A2 passa a poder atuar."""
    matricular(rp.u.admin_a, rp.joao.pk, rp.t_a2.pk)
    assert vinc(rp, rp.gestor_a2).estudante_id == rp.joao.pk


def test_auditoria_sem_nomes(rp):
    vinc(rp, nome="Sigilosa Responsável")
    r = RegistroAuditoria.objects.get(acao="responsavel.vinculado")
    assert "Sigilosa" not in f"{r.antes}{r.depois}{r.contexto}{r.entidade_id}"
    assert r.escola_id == rp.a1.pk


def test_encerrar_vinculo(rp):
    v = vinc(rp)
    with pytest.raises(ValidationError):
        encerrar_vinculo(rp.sec_a1, v.pk, "x")
    with pytest.raises(PermissionDenied):
        encerrar_vinculo(rp.u.prof_a1, v.pk, "guarda alterada")
    with pytest.raises(Http404):
        encerrar_vinculo(rp.gestor_a2, v.pk, "guarda alterada")
    encerrar_vinculo(rp.sec_a1, v.pk, "guarda alterada pela justiça")
    v.refresh_from_db()
    assert v.fim is not None
    with pytest.raises(ValidationError):
        encerrar_vinculo(rp.sec_a1, v.pk, "de novo outro motivo")
    assert RegistroAuditoria.objects.filter(acao="responsavel.vinculo_encerrado").count() == 1


# --- Conta de acesso -------------------------------------------------------------------------


def test_so_gestao_associa_conta(rp):
    v = vinc(rp)
    for quem in (rp.sec_a1, rp.u.prof_a1):
        with pytest.raises(PermissionDenied):
            associar_conta(quem, v.responsavel_id, rp.conta.pk)
    with pytest.raises(Http404):
        associar_conta(rp.gestor_a2, v.responsavel_id, rp.conta.pk)
    associar_conta(rp.u.gestor_a1, v.responsavel_id, rp.conta.pk)
    v.responsavel.refresh_from_db()
    assert v.responsavel.conta_id == rp.conta.pk
    assert RegistroAuditoria.objects.filter(acao="responsavel.conta_associada").count() == 1


@pytest.mark.parametrize("caso", ["superusuario", "staff", "com_vinculo", "inativa", "lixo"])
def test_contas_inadequadas_sao_recusadas(rp, caso):
    v = vinc(rp)
    if caso == "superusuario":
        conta = rp.u.superuser.pk
    elif caso == "staff":
        conta = Usuario.objects.create_user(email="st@exemplo.invalid", is_staff=True).pk
    elif caso == "com_vinculo":
        conta = rp.u.prof_a1.pk
    elif caso == "inativa":
        conta = Usuario.objects.create_user(email="in@exemplo.invalid", is_active=False).pk
    else:
        conta = "1 OR 1=1"
    with pytest.raises(ValidationError):
        associar_conta(rp.u.gestor_a1, v.responsavel_id, conta)
    v.responsavel.refresh_from_db()
    assert v.responsavel.conta_id is None


def test_conta_unica_e_responsavel_com_conta_unica(rp):
    v1 = vinc(rp)
    v2 = vinc(rp, estudante=rp.maria, nome="Outro Responsável")
    associar_conta(rp.u.gestor_a1, v1.responsavel_id, rp.conta.pk)
    with pytest.raises(ValidationError):
        associar_conta(rp.u.gestor_a1, v2.responsavel_id, rp.conta.pk)
    with pytest.raises(ValidationError):
        associar_conta(rp.u.gestor_a1, v1.responsavel_id, rp.conta2.pk)


def test_associar_exige_vinculo_aberto_no_escopo(rp):
    v = vinc(rp)
    encerrar_vinculo(rp.sec_a1, v.pk, "vínculo encerrado")
    with pytest.raises(Http404):
        associar_conta(rp.u.gestor_a1, v.responsavel_id, rp.conta.pk)
    with pytest.raises(Http404):
        associar_conta(rp.u.gestor_a1, 999999, rp.conta.pk)


# --- Escopo do responsável -------------------------------------------------------------------


def _com_conta(rp, estudante=None, conta=None):
    v = vinc(rp, estudante=estudante)
    associar_conta(rp.u.gestor_a1, v.responsavel_id, (conta or rp.conta).pk)
    return v


def test_responsavel_ve_so_os_proprios_estudantes(rp):
    _com_conta(rp)
    assert set(pol.estudantes_do_responsavel(rp.conta)) == {rp.joao}
    assert pol.obter_estudante_do_responsavel(rp.conta, rp.joao.pk) == rp.joao
    for alheio in (rp.maria, rp.beto):
        with pytest.raises(Http404):
            pol.obter_estudante_do_responsavel(rp.conta, alheio.pk)
    with pytest.raises(Http404):
        pol.obter_estudante_do_responsavel(rp.conta, "abc")


def test_vinculo_encerrado_ou_futuro_ou_conta_inativa_nao_da_acesso(rp):
    v = _com_conta(rp)
    VinculoResponsavel.objects.filter(pk=v.pk).update(inicio=rp.hoje + timedelta(days=5))
    assert not pol.estudantes_do_responsavel(rp.conta).exists()
    VinculoResponsavel.objects.filter(pk=v.pk).update(inicio=rp.hoje)
    assert pol.estudantes_do_responsavel(rp.conta).exists()
    rp.conta.is_active = False
    assert not pol.estudantes_do_responsavel(rp.conta).exists()
    rp.conta.is_active = True
    encerrar_vinculo(rp.sec_a1, v.pk, "guarda alterada")
    VinculoResponsavel.objects.filter(pk=v.pk).update(
        inicio=rp.hoje - timedelta(days=9), fim=rp.hoje - timedelta(days=1)
    )
    assert not pol.estudantes_do_responsavel(rp.conta).exists()


def test_anonimo_e_professor_nao_ganham_acesso_de_responsavel(rp):
    from django.contrib.auth.models import AnonymousUser

    _com_conta(rp)
    assert not pol.estudantes_do_responsavel(AnonymousUser()).exists()
    assert not pol.estudantes_do_responsavel(None).exists()
    assert not pol.estudantes_do_responsavel(rp.u.prof_a1).exists()


def test_conta_de_responsavel_nao_enxerga_escolas(rp):
    from apps.instituicoes import policies

    _com_conta(rp)
    assert not policies.escolas_acessiveis(rp.conta).exists()
    assert policies.papeis_na_escola(rp.conta, rp.a1) == set()


# --- Banco -----------------------------------------------------------------------------------


def test_banco_impede_vinculo_aberto_duplicado_e_fim_invalido(rp):
    v = vinc(rp)
    with pytest.raises(IntegrityError), transaction.atomic():
        VinculoResponsavel.objects.create(
            estudante=v.estudante, responsavel=v.responsavel, parentesco="pai", inicio=rp.hoje
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        VinculoResponsavel.objects.filter(pk=v.pk).update(fim=rp.hoje - timedelta(days=3))


def test_responsavel_de_outra_rede_e_recusado(rp):
    outro = Responsavel.objects.create(rede=rp.rede_b, nome_completo="Alheio")
    with pytest.raises(ValidationError):
        VinculoResponsavel.objects.create(
            estudante=rp.joao, responsavel=outro, parentesco="pai", inicio=rp.hoje
        )


def test_nao_apaga_responsavel_nem_conta_com_vinculo(rp):
    from django.db.models import ProtectedError

    v = _com_conta(rp)
    with pytest.raises(ProtectedError):
        v.responsavel.delete()
    with pytest.raises(ProtectedError):
        rp.conta.delete()


def test_papel_nao_esta_no_enum_de_responsavel():
    assert "responsavel" not in {p.value for p in Papel}
    assert Vinculo._meta.get_field("papel")


def test_superusuario_sem_staff_tambem_e_recusado(rp):
    v = vinc(rp)
    conta = Usuario.objects.create_user(email="super.sem.staff@exemplo.invalid", is_superuser=True)
    assert not conta.is_staff
    with pytest.raises(ValidationError):
        associar_conta(rp.u.gestor_a1, v.responsavel_id, conta.pk)
