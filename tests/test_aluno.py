"""Contas de aluno: associação, isolamento por objeto (IDOR/BOLA), API e auditoria."""

import json
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.boletim import boletim_do_aluno
from apps.avaliacao.configuracao import atualizar_configuracao
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.registros import registrar_parecer
from apps.estudantes.policies import estudantes_do_aluno
from apps.estudantes.services import associar_conta_aluno, desassociar_conta_aluno
from apps.frequencia.services import frequencia_do_aluno
from apps.identidade.models import Usuario
from apps.responsaveis.services import associar_conta, vincular_responsavel
from tests.helpers import token_para
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_boletim import bo  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import modelo_parecer

pytestmark = pytest.mark.django_db


@pytest.fixture
def al(bo):  # noqa: F811
    bo.conta_joao = Usuario.objects.create_user(email="joao.aluno@exemplo.invalid")
    bo.conta_maria = Usuario.objects.create_user(email="maria.aluna@exemplo.invalid")
    associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, bo.conta_joao.pk)
    associar_conta_aluno(bo.u.gestor_a1, bo.maria.pk, bo.conta_maria.pk)
    return bo


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="aluno"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


# --- Associação ------------------------------------------------------------------------------


def test_gestor_associa_e_audita_sem_dados_pessoais(bo):  # noqa: F811
    conta = Usuario.objects.create_user(email="a1@exemplo.invalid")
    e = associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, conta.pk)
    assert e.conta_id == conta.pk
    r = RegistroAuditoria.objects.get(acao="estudante.conta_associada")
    assert r.depois == {"conta_id": conta.pk}
    assert "a1@exemplo" not in json.dumps([r.depois, r.contexto])


@pytest.mark.parametrize("quem", ["sec_a1", "prof_a1"])
def test_secretaria_e_professor_nao_associam(bo, quem):  # noqa: F811
    conta = Usuario.objects.create_user(email="a2@exemplo.invalid")
    usuario = bo.sec_a1 if quem == "sec_a1" else bo.u.prof_a1
    with pytest.raises(PermissionDenied):
        associar_conta_aluno(usuario, bo.joao.pk, conta.pk)


def test_fora_do_escopo_e_404(bo):  # noqa: F811
    conta = Usuario.objects.create_user(email="a3@exemplo.invalid")
    for quem in (bo.u.gestor_b1, bo.gestor_a2, bo.u.sem_vinculo):
        with pytest.raises(Http404):
            associar_conta_aluno(quem, bo.joao.pk, conta.pk)


def test_conta_com_outro_perfil_ou_privilegio_e_recusada(bo):  # noqa: F811
    for conta in (bo.u.prof_a1, bo.u.superuser, bo.mae):
        with pytest.raises(ValidationError):
            associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, conta.pk)
    staff = Usuario.objects.create_user(email="staff@exemplo.invalid", is_staff=True)
    with pytest.raises(ValidationError):
        associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, staff.pk)


def test_uma_conta_um_estudante_e_um_estudante_uma_conta(bo):  # noqa: F811
    c1 = Usuario.objects.create_user(email="u1@exemplo.invalid")
    c2 = Usuario.objects.create_user(email="u2@exemplo.invalid")
    associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, c1.pk)
    with pytest.raises(ValidationError):
        associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, c2.pk)
    with pytest.raises(ValidationError):
        associar_conta_aluno(bo.u.gestor_a1, bo.maria.pk, c1.pk)


def test_conta_de_aluno_nao_vira_responsavel(bo):  # noqa: F811
    c = Usuario.objects.create_user(email="u3@exemplo.invalid")
    associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, c.pk)
    v = vincular_responsavel(bo.sec_a1, bo.maria.pk, "Pai Fictício", "pai")
    with pytest.raises(ValidationError):
        associar_conta(bo.u.gestor_a1, v.responsavel_id, c.pk)


def test_conta_invalida_ou_inativa(bo):  # noqa: F811
    inativa = Usuario.objects.create_user(email="i@exemplo.invalid", is_active=False)
    for cid in (inativa.pk, 999999, "x", None):
        with pytest.raises(ValidationError):
            associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, cid)


def test_desassociar_tira_o_acesso_e_audita(al):
    desassociar_conta_aluno(al.u.gestor_a1, al.joao.pk)
    assert not estudantes_do_aluno(al.conta_joao).exists()
    assert RegistroAuditoria.objects.filter(acao="estudante.conta_removida").count() == 1
    with pytest.raises(ValidationError):
        desassociar_conta_aluno(al.u.gestor_a1, al.joao.pk)
    with pytest.raises(PermissionDenied):
        desassociar_conta_aluno(al.sec_a1, al.maria.pk)


def test_conta_inativa_nao_enxerga_nada(al):
    Usuario.objects.filter(pk=al.conta_joao.pk).update(is_active=False)
    al.conta_joao.refresh_from_db()
    assert not estudantes_do_aluno(al.conta_joao).exists()


# --- Isolamento (IDOR/BOLA) -------------------------------------------------------------------


def test_aluno_so_ve_a_propria_matricula(al):
    assert list(estudantes_do_aluno(al.conta_joao)) == [al.joao]
    assert boletim_do_aluno(al.conta_joao, al.m_joao.pk)["matricula_id"] == al.m_joao.pk
    for outro in (al.m_maria.pk, 999999):
        with pytest.raises(Http404):
            boletim_do_aluno(al.conta_joao, outro)
        with pytest.raises(Http404):
            frequencia_do_aluno(al.conta_joao, outro)


def test_quem_nao_e_aluno_nao_usa_a_area_do_aluno(al):
    for quem in (al.u.prof_a1, al.u.gestor_a1, al.u.superuser, al.mae):
        assert not estudantes_do_aluno(quem).exists()
        with pytest.raises(Http404):
            boletim_do_aluno(quem, al.m_joao.pk)


def test_api_lista_so_a_propria_matricula(al):
    r = api(al.conta_joao).get(url("aluno_matriculas"))
    assert r.status_code == 200
    corpo = r.json()
    assert [i["matricula"] for i in corpo["resultados"]] == [al.m_joao.pk]
    assert api(al.u.prof_a1).get(url("aluno_matriculas")).json()["total"] == 0


def test_api_boletim_frequencia_calendario_do_outro_aluno_e_404(al):
    c = api(al.conta_joao)
    hoje = timezone.localdate()
    q = f"?de={hoje}&ate={hoje + timedelta(days=30)}"
    assert c.get(url("aluno_boletim", al.m_joao.pk)).status_code == 200
    assert c.get(url("aluno_frequencia", al.m_joao.pk)).status_code == 200
    assert c.get(url("aluno_calendario", al.m_joao.pk) + q).status_code == 200
    for nome in ("aluno_boletim", "aluno_frequencia"):
        assert c.get(url(nome, al.m_maria.pk)).status_code == 404
    assert c.get(url("aluno_calendario", al.m_maria.pk) + q).status_code == 404


def test_boletim_do_aluno_nao_traz_parecer_nem_dado_interno(al):
    r = api(al.conta_joao).get(url("aluno_boletim", al.m_joao.pk))
    corpo = r.json()
    assert corpo["pareceres"] == []
    assert "Cache-Control" in r.headers and r.headers["Cache-Control"] == "no-store"


def test_escopo_do_token_separa_os_perfis(al):
    # token de responsável não abre área do aluno, e o de aluno não abre a do responsável
    assert api(al.conta_joao, "responsavel").get(url("aluno_matriculas")).status_code == 403
    assert api(al.conta_joao, "aluno").get(url("resp_estudantes")).status_code == 403
    assert api(al.conta_joao, "perfil").get(url("aluno_matriculas")).status_code == 403


def test_sem_autenticacao_401(al):
    assert Client().get(url("aluno_matriculas")).status_code == 401


def test_leitura_do_aluno_e_auditada_sem_dado_pessoal(al):
    api(al.conta_joao).get(url("aluno_boletim", al.m_joao.pk))
    api(al.conta_joao).get(url("aluno_frequencia", al.m_joao.pk))
    for acao in ("boletim.consultado", "frequencia.consultada"):
        r = RegistroAuditoria.objects.filter(acao=acao).latest("pk")
        assert r.contexto["perfil"] == "aluno"
        assert al.joao.nome_completo not in json.dumps(r.contexto)


def test_api_do_aluno_e_somente_leitura(al):
    c = api(al.conta_joao)
    for nome, args in (
        ("aluno_matriculas", ()),
        ("aluno_boletim", (al.m_joao.pk,)),
        ("aluno_frequencia", (al.m_joao.pk,)),
        ("aluno_calendario", (al.m_joao.pk,)),
    ):
        for metodo in ("post", "put", "patch", "delete"):
            r = getattr(c, metodo)(url(nome, *args), data="{}", content_type="application/json")
            assert r.status_code == 405, (nome, metodo)


def test_parecer_nao_chega_ao_aluno_mesmo_com_a_chave_do_responsavel(al):
    modelo_parecer(al)
    registrar_parecer(al.u.prof_a1, al.m_joao.pk, al.p1.pk, "Parecer interno do período.")
    atualizar_configuracao(al.u.admin_a, al.rede_a.pk, parecer_visivel_ao_responsavel=True)
    fechar_periodo(al.u.gestor_a1, al.t_a1.pk, al.p1.pk, permitir_pendencias=True)
    assert api(al.mae, "responsavel").get(url("resp_boletim", al.m_joao.pk)).json()["pareceres"]
    corpo = api(al.conta_joao).get(url("aluno_boletim", al.m_joao.pk)).json()
    assert corpo["pareceres"] == [] and "Parecer interno" not in json.dumps(corpo)
