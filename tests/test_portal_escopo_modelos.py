"""Escopo do modelo (escola e disciplina) na tela de modelos: só dados da própria rede."""

from types import SimpleNamespace

import pytest
from django.urls import reverse

from apps.avaliacao.configuracao import modelo_aplicavel
from apps.avaliacao.models import ModeloAvaliacao
from apps.estrutura_academica.models import Disciplina
from apps.instituicoes.models import Escola
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_portal_modelos import criar, url

pytestmark = pytest.mark.django_db


@pytest.fixture
def pe(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.escola_b = Escola.objects.exclude(rede_id=x.ano.rede_id).first()
    x.disc_b = Disciplina.objects.create(rede=x.escola_b.rede, nome="Outra rede")
    return x


def test_formulario_lista_so_escolas_e_disciplinas_da_rede(client, pe):
    logar(client, pe.u.admin_a)
    html = client.get(url(pe)).content.decode()
    assert "Escola A1" in html and "Matemática" in html
    assert "Escola B1" not in html and "Outra rede" not in html


def test_cria_modelo_de_escola_e_de_disciplina(client, pe):
    logar(client, pe.u.admin_a)
    r = criar(client, pe, escola=pe.g_mat.turma.escola_id, disciplina=pe.mat.pk, nome="Só mat A1")
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    m = ModeloAvaliacao.objects.get()
    assert m.escola_id == pe.g_mat.turma.escola_id and m.disciplina_id == pe.mat.pk
    html = client.get(r["Location"]).content.decode()
    assert "Escola A1" in html and "Matemática" in html


@pytest.mark.parametrize("campo", ["escola", "disciplina"])
def test_escopo_de_outra_rede_ou_lixo_e_recusado_sem_500(client, pe, campo):
    logar(client, pe.u.admin_a)
    de_fora = {"escola": pe.escola_b.pk, "disciplina": pe.disc_b.pk}[campo]
    for valor in (de_fora, "lixo", 999999):
        r = criar(client, pe, **{campo: valor})
        assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not ModeloAvaliacao.objects.exists()


def test_publicado_com_escopo_vale_so_para_aquela_disciplina(client, pe):
    logar(client, pe.u.admin_a)
    criar(client, pe, disciplina=pe.mat.pk, nome="Só mat")
    m = ModeloAvaliacao.objects.get()
    client.post(url(pe), {"acao": "publicar", "modelo": m.pk})
    assert modelo_aplicavel(pe.g_mat).pk == m.pk
    assert modelo_aplicavel(pe.g_por) is None


def test_modelo_de_escola_nao_vale_em_outra_escola(client, pe):
    logar(client, pe.u.admin_a)
    outra = Escola.objects.filter(rede_id=pe.ano.rede_id).exclude(pk=pe.g_mat.turma.escola_id)
    criar(client, pe, escola=outra.first().pk, nome="Outra escola")
    client.post(url(pe), {"acao": "publicar", "modelo": ModeloAvaliacao.objects.get().pk})
    assert modelo_aplicavel(pe.g_mat) is None


def test_nova_versao_mantem_o_escopo(client, pe):
    logar(client, pe.u.admin_a)
    criar(client, pe, disciplina=pe.mat.pk)
    m = ModeloAvaliacao.objects.get()
    client.post(url(pe), {"acao": "publicar", "modelo": m.pk})
    client.post(url(pe), {"acao": "nova_versao", "modelo": m.pk})
    v2 = ModeloAvaliacao.objects.get(versao=2)
    assert v2.disciplina_id == pe.mat.pk


def test_gestor_nao_cria_modelo_com_escopo(client, pe):
    logar(client, pe.u.gestor_a1)
    assert criar(client, pe, disciplina=pe.mat.pk).status_code == 403
    assert reverse("portal:modelos", args=[pe.ano.pk])
    assert not ModeloAvaliacao.objects.exists()
