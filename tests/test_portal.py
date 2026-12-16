"""Telas do portal: acesso, escopo (IDOR) e conteúdo. Testa pelo cliente HTTP."""

from decimal import Decimal  # noqa: F401
from types import SimpleNamespace

import pytest
from django.urls import reverse

from apps.avaliacao.configuracao import atualizar_configuracao
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.registros import registrar_parecer
from apps.avaliacao.services import lancar_nota
from apps.identidade.models import Usuario
from apps.responsaveis.services import associar_conta, vincular_responsavel
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import modelo_parecer

pytestmark = pytest.mark.django_db


@pytest.fixture
def po(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.mae = Usuario.objects.create_user(email="mae.portal@exemplo.invalid")
    v = vincular_responsavel(x.sec_a1, x.m_joao.estudante_id, "Mãe Fictícia", "mae")
    associar_conta(x.u.gestor_a1, v.responsavel_id, x.mae.pk)
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_joao.pk, x.p1.pk, 8)
    return x


def ver(cliente, nome, *args):
    return cliente.get(reverse(nome, args=args))


def test_anonimo_vai_para_o_login(client, po):
    for nome, args in [
        ("portal:painel", ()),
        ("portal:turma", (po.t_a1.pk,)),
        ("portal:boletim", (po.m_joao.pk,)),
        ("portal:boletim_responsavel", (po.m_joao.pk,)),
    ]:
        r = ver(client, nome, *args)
        assert r.status_code == 302 and "/entrar/" in r["Location"], nome


def test_mfa_pendente_nao_ve_nada(client, po):
    from django_otp.plugins.otp_totp.models import TOTPDevice

    TOTPDevice.objects.create(user=po.u.gestor_a1, name="d", confirmed=True)
    client.force_login(po.u.gestor_a1)  # sem verificar o segundo fator
    r = ver(client, "portal:boletim", po.m_joao.pk)
    assert r.status_code == 302 and "mfa" in r["Location"]


def test_painel_por_perfil(client, po):
    logar(client, po.u.prof_a1)
    r = ver(client, "portal:painel")
    assert r.status_code == 200 and po.t_a1.nome in r.content.decode()
    logar(client, po.mae)
    html = ver(client, "portal:painel").content.decode()
    assert po.m_joao.estudante.nome_completo in html and "Minhas turmas" not in html


def test_painel_vazio_para_quem_nao_tem_nada(client, po):
    logar(client, po.u.sem_vinculo)
    assert "ainda não tem turmas" in ver(client, "portal:painel").content.decode()


def test_equipe_ve_turma_e_boletim(client, po):
    for quem in (po.u.prof_a1, po.sec_a1, po.u.gestor_a1):
        logar(client, quem)
        assert (
            po.m_joao.estudante.nome_completo
            in ver(client, "portal:turma", po.t_a1.pk).content.decode()
        )
        html = ver(client, "portal:boletim", po.m_joao.pk).content.decode()
        assert "Matemática" in html and "8,00" in html


@pytest.mark.parametrize("quem", ["prof2", "gestor_a2"])
def test_fora_do_escopo_da_equipe_e_404(client, po, quem):
    logar(client, getattr(po, quem))
    assert ver(client, "portal:turma", po.t_a1.pk).status_code == 404
    assert ver(client, "portal:boletim", po.m_joao.pk).status_code == 404


def test_outra_rede_e_404_e_responsavel_nao_usa_tela_da_equipe(client, po):
    logar(client, po.u.gestor_b1)
    assert ver(client, "portal:boletim", po.m_joao.pk).status_code == 404
    logar(client, po.mae)
    assert ver(client, "portal:boletim", po.m_joao.pk).status_code == 404
    assert ver(client, "portal:turma", po.t_a1.pk).status_code == 404


def test_responsavel_ve_so_o_filho(client, po):
    logar(client, po.mae)
    r = ver(client, "portal:boletim_responsavel", po.m_joao.pk)
    assert r.status_code == 200 and "8,00" in r.content.decode()
    assert ver(client, "portal:boletim_responsavel", po.m_maria.pk).status_code == 404
    logar(client, po.u.prof_a1)
    assert ver(client, "portal:boletim_responsavel", po.m_joao.pk).status_code == 404


def test_parecer_no_boletim_do_responsavel_depende_da_chave(client, po):
    modelo_parecer(po)
    registrar_parecer(po.u.prof_a1, po.m_joao.pk, po.p1.pk, "Texto <b>do</b> parecer.")
    fechar_periodo(po.u.gestor_a1, po.t_a1.pk, po.p1.pk, permitir_pendencias=True)
    logar(client, po.mae)
    assert (
        "do</b> parecer"
        not in ver(client, "portal:boletim_responsavel", po.m_joao.pk).content.decode()
    )
    atualizar_configuracao(po.u.admin_a, po.rede_a.pk, parecer_visivel_ao_responsavel=True)
    html = ver(client, "portal:boletim_responsavel", po.m_joao.pk).content.decode()
    assert "Parecer descritivo" in html
    assert "&lt;b&gt;do&lt;/b&gt;" in html and "<b>do</b>" not in html  # escapado (XSS)


def test_so_metodo_get_e_ids_invalidos(client, po):
    logar(client, po.sec_a1)
    assert client.post(reverse("portal:painel")).status_code == 405
    assert client.get("/boletim/999999/").status_code == 404
    assert client.get("/boletim/abc/").status_code == 404


def test_cabecalhos_e_html_sem_script_inline(client, po):
    logar(client, po.sec_a1)
    r = ver(client, "portal:boletim", po.m_joao.pk)
    html = r.content.decode()
    assert "<script" not in html and 'style="' not in html
    assert "Content-Security-Policy" in r.headers and 'lang="pt-br"' in html
    assert 'id="conteudo"' in html and "Pular para o conteúdo" in html


def test_login_leva_ao_painel(client, po):
    po.u.prof_a1.set_password("senha-forte-de-teste-123")
    po.u.prof_a1.save()
    r = client.post(
        reverse("identidade:entrar"),
        {"username": po.u.prof_a1.email, "password": "senha-forte-de-teste-123"},
    )
    assert r.status_code == 302 and r.url == "/painel/"


def test_painel_mostra_os_acessos_de_cada_perfil(client, po):
    logar(client, po.mae)
    html = ver(client, "portal:painel").content.decode()
    assert "Responsável" in html and "Equipe da escola" not in html
    logar(client, po.u.prof_a1)
    html = ver(client, "portal:painel").content.decode()
    assert "Equipe da escola" in html and "Responsável" not in html
