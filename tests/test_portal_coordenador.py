"""Coordenador pedagógico no portal: só lança (exceto frequência) quando a rede ligou a chave."""

from types import SimpleNamespace

import pytest
from django.urls import reverse

from apps.avaliacao.configuracao import atualizar_configuracao
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pc(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.escola = x.g_mat.turma.escola
    x.coord = Usuario.objects.create_user(email="coord.portal@exemplo.invalid")
    Vinculo.objects.create(
        usuario=x.coord, papel=Papel.COORDENADOR, rede=x.ano.rede, escola=x.escola
    )
    return x


def ligar(pc, valor=True):
    atualizar_configuracao(pc.u.admin_a, pc.ano.rede_id, coordenador_pode_lancar=valor)


def u(nome, g):
    return reverse(f"portal:{nome}", args=[g.pk])


LANCAMENTO = ("notas", "avaliacoes", "conceitos", "recuperacao")


def test_sem_a_chave_nada_do_lancamento(client, pc):
    logar(client, pc.coord)
    assert client.get(reverse("portal:turma", args=[pc.t_a1.pk])).status_code == 404
    for nome in LANCAMENTO:
        assert client.get(u(nome, pc.g_mat)).status_code == 403, nome


def test_com_a_chave_lanca_mas_nao_registra_frequencia(client, pc):
    ligar(pc)
    logar(client, pc.coord)
    for nome in LANCAMENTO:
        assert client.get(u(nome, pc.g_mat)).status_code == 200, nome
    assert client.get(u("frequencia", pc.g_mat)).status_code == 403


def test_turma_do_coordenador_mostra_lancamento_sem_frequencia_nem_boletim(client, pc):
    ligar(pc)
    logar(client, pc.coord)
    html = client.get(reverse("portal:turma", args=[pc.t_a1.pk])).content.decode()
    assert u("notas", pc.g_mat) in html and u("recuperacao", pc.g_mat) in html
    assert u("frequencia", pc.g_mat) not in html
    assert reverse("portal:boletim", args=[pc.m_joao.pk]) not in html
    assert reverse("portal:fechamento", args=[pc.t_a1.pk]) not in html
    assert client.get(reverse("portal:boletim", args=[pc.m_joao.pk])).status_code == 404
    assert client.get(reverse("portal:fechamento", args=[pc.t_a1.pk])).status_code == 403


def test_coordenador_lanca_nota_e_recuperacao_pela_tela(client, pc):
    ligar(pc)
    logar(client, pc.coord)
    r = client.post(u("notas", pc.g_mat), {"periodo": pc.p1.pk, f"n_{pc.m_joao.pk}": "3"})
    assert r.status_code == 302
    r = client.post(u("recuperacao", pc.g_mat), {"acao": "recuperacao", f"r_{pc.m_joao.pk}": "6"})
    assert r.status_code == 302
    r = client.post(
        u("recuperacao", pc.g_mat),
        {"acao": "conselho", "matricula": pc.m_joao.pk, "justificativa": "Justificativa ok."},
    )
    assert r.status_code == 403  # conselho continua só da gestão


def test_coordenador_de_outra_escola_ou_chave_desligada_depois(client, pc):
    ligar(pc)
    outra = Usuario.objects.create_user(email="coord.outra@exemplo.invalid")
    escola2 = type(pc.escola).objects.filter(rede=pc.escola.rede).exclude(pk=pc.escola.pk).first()
    Vinculo.objects.create(usuario=outra, papel=Papel.COORDENADOR, rede=pc.ano.rede, escola=escola2)
    logar(client, outra)
    assert client.get(u("notas", pc.g_mat)).status_code == 404
    ligar(pc, False)
    logar(client, pc.coord)
    assert client.get(u("notas", pc.g_mat)).status_code == 403


def test_professor_continua_igual(client, pc):
    logar(client, pc.u.prof_a1)
    html = client.get(reverse("portal:turma", args=[pc.t_a1.pk])).content.decode()
    assert u("frequencia", pc.g_mat) in html
    assert reverse("portal:boletim", args=[pc.m_joao.pk]) in html


def test_chave_ligada_nao_da_acesso_a_outros_papeis(client, pc):
    ligar(pc)
    logar(client, pc.prof2)  # professor da escola, mas não desta turma/disciplina
    assert client.get(reverse("portal:turma", args=[pc.t_a1.pk])).status_code == 404
    for nome in LANCAMENTO:
        assert client.get(u(nome, pc.g_mat)).status_code == 403, nome
