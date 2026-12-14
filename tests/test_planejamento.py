"""Planejamento pedagógico: quem escreve, quem lê, versões, rascunho privado e escopo."""

# ruff: noqa: F811
import json
from datetime import date
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.planejamento import services as sv
from apps.planejamento.models import PlanoDeAula, PlanoVersao
from tests.helpers import verificar
from tests.test_boletim import _av, _esc_base, _fq, bo  # noqa: F401

pytestmark = pytest.mark.django_db

DIA = date(2026, 5, 4)


@pytest.fixture
def pl(bo):
    x = SimpleNamespace(**vars(bo))
    x.coord = Usuario.objects.create_user(email="coord.pl@exemplo.invalid")
    Vinculo.objects.create(usuario=x.coord, papel=Papel.COORDENADOR, rede=x.rede_a, escola=x.a1)
    verificar(x.coord)
    return x


def novo(x, quem=None, grade=None, publicar=False, **k):
    dados = {"data": DIA, "tema": "Frações", "objetivos": "Somar frações.", "atividades": "Jogo."}
    dados.update(k)
    return sv.criar(quem or x.u.prof_a1, (grade or x.g_mat).pk, publicar=publicar, **dados)


# --- Escrita -----------------------------------------------------------------------------------


def test_professor_titular_cria_rascunho_com_versao_1(pl):
    p = novo(pl)
    assert (p.estado, p.versao, p.autor_id) == ("rascunho", 1, pl.u.prof_a1.pk)
    assert p.versoes.get().tema == "Frações"


def test_so_o_professor_atribuido_escreve_ninguem_mais(pl):
    for quem in (pl.prof2, pl.coord, pl.u.gestor_a1, pl.u.admin_a, pl.sec_a1):
        with pytest.raises(PermissionDenied):
            novo(pl, quem)
    assert not PlanoDeAula.objects.exists()


def test_fora_do_escopo_e_404_e_mfa_pendente_barra(pl):
    for quem in (pl.u.gestor_b1, pl.gestor_a2, pl.u.sem_vinculo):
        with pytest.raises(Http404):
            novo(pl, quem)
    with pytest.raises(PermissionDenied):
        novo(pl, Usuario.objects.get(pk=pl.u.gestor_a1.pk))
    with pytest.raises(Http404):
        sv.criar(pl.u.prof_a1, "x", DIA, "t", "o", "a")


@pytest.mark.parametrize(
    "campo",
    [
        {"tema": ""},
        {"tema": "t" * 121},
        {"objetivos": " "},
        {"objetivos": "o" * 2001},
        {"atividades": ""},
        {"atividades": "a" * 3001},
        {"tema": None},
        {"data": date(2025, 12, 31)},
        {"data": date(2027, 1, 1)},
        {"data": "ontem"},
        {"data": 20260504},
        {"data": None},
    ],
)
def test_validacoes(pl, campo):
    with pytest.raises(ValidationError):
        novo(pl, **campo)
    assert not PlanoDeAula.objects.exists()


def test_data_em_texto_iso_e_limites_do_ano_sao_aceitos(pl):
    assert novo(pl, data="2026-05-04").data == DIA
    assert novo(pl, data=pl.ano.inicio).pk and novo(pl, data=pl.ano.fim).pk


def test_texto_sem_controles_e_html_vira_texto(pl):
    p = novo(pl, tema="a\x00b", objetivos="<script>1</script>")
    assert p.tema == "ab" and p.objetivos == "<script>1</script>"


def test_editar_cria_versao_e_sem_mudanca_nao(pl):
    p = novo(pl)
    p = sv.editar(pl.u.prof_a1, p.pk, DIA, "Frações", "Somar frações.", "Jogo.")
    assert p.versao == 1 and PlanoVersao.objects.count() == 1
    p = sv.editar(pl.u.prof_a1, p.pk, DIA, "Decimais", "Somar frações.", "Jogo.")
    assert p.versao == 2
    assert [v.tema for v in p.versoes.all()] == ["Frações", "Decimais"]


def test_versoes_imutaveis(pl):
    v = novo(pl).versoes.get()
    v.tema = "x"
    with pytest.raises(ValidationError):
        v.save()
    with pytest.raises(ValidationError):
        v.delete()


def test_so_o_autor_edita_e_publica(pl):
    p = novo(pl, publicar=True)
    for quem in (pl.coord, pl.u.gestor_a1):
        with pytest.raises(PermissionDenied):
            sv.editar(quem, p.pk, DIA, "x", "y", "z")
        with pytest.raises(PermissionDenied):
            sv.publicar(quem, p.pk)
    for fora in (pl.prof2, pl.u.gestor_b1, pl.sec_a1):
        with pytest.raises(Http404):
            sv.editar(fora, p.pk, DIA, "x", "y", "z")


def test_autor_que_perdeu_a_disciplina_nao_edita(pl):
    p = novo(pl, publicar=True)
    pl.g_mat.professor = pl.prof2
    pl.g_mat.save()
    with pytest.raises(PermissionDenied):
        sv.editar(pl.u.prof_a1, p.pk, DIA, "x", "y", "z")
    with pytest.raises(PermissionDenied):
        sv.publicar(pl.u.prof_a1, p.pk)


def test_publicar_e_idempotente_e_audita_uma_vez(pl):
    p = novo(pl)
    sv.publicar(pl.u.prof_a1, p.pk)
    sv.publicar(pl.u.prof_a1, p.pk)
    assert PlanoDeAula.objects.get().estado == "publicado"
    assert RegistroAuditoria.objects.filter(acao="plano.publicado").count() == 1


# --- Leitura -----------------------------------------------------------------------------------


def test_rascunho_so_o_autor_ve(pl):
    p = novo(pl)
    assert sv.ler(pl.u.prof_a1, p.pk).pk == p.pk
    for quem in (pl.coord, pl.u.gestor_a1, pl.u.admin_a, pl.prof2, pl.sec_a1):
        with pytest.raises(Http404):
            sv.ler(quem, p.pk)
        with pytest.raises(Http404):
            sv.historico(quem, p.pk)


def test_publicado_leitores_sao_coordenacao_gestao_e_admin(pl):
    p = novo(pl, publicar=True)
    for quem in (pl.coord, pl.u.gestor_a1, pl.u.admin_a):
        assert sv.ler(quem, p.pk).pk == p.pk
    for quem in (pl.prof2, pl.sec_a1):  # outro professor e secretaria não leem
        with pytest.raises(Http404):
            sv.ler(quem, p.pk)
    for quem in (pl.u.gestor_b1, pl.gestor_a2, pl.u.sem_vinculo, pl.mae):
        with pytest.raises(Http404):
            sv.ler(quem, p.pk)


def test_listas_por_disciplina(pl):
    r = novo(pl)
    pub = novo(pl, publicar=True, tema="Outro")
    _, meus = sv.da_disciplina(pl.u.prof_a1, pl.g_mat.pk)
    assert {x.pk for x in meus} == {r.pk, pub.pk}
    _, vistos = sv.da_disciplina(pl.coord, pl.g_mat.pk)
    assert {x.pk for x in vistos} == {pub.pk}
    with pytest.raises(PermissionDenied):
        sv.da_disciplina(pl.prof2, pl.g_mat.pk)
    with pytest.raises(PermissionDenied):
        sv.da_disciplina(pl.sec_a1, pl.g_mat.pk)
    for fora in (pl.u.gestor_b1, pl.gestor_a2, pl.mae):
        with pytest.raises(Http404):
            sv.da_disciplina(fora, pl.g_mat.pk)


def test_lista_da_escola_so_publicados_e_so_leitores(pl):
    novo(pl)
    pub = novo(pl, publicar=True)
    _, itens = sv.da_escola(pl.coord, pl.a1.pk)
    assert [x.pk for x in itens] == [pub.pk]
    assert not list(sv.da_escola(pl.coord, pl.a1.pk, de=date(2026, 6, 1))[1])
    assert not list(sv.da_escola(pl.coord, pl.a1.pk, ate=date(2026, 1, 1))[1])
    for quem in (pl.u.prof_a1, pl.sec_a1):
        with pytest.raises(PermissionDenied):
            sv.da_escola(quem, pl.a1.pk)
    for fora in (pl.u.gestor_b1, pl.gestor_a2):
        with pytest.raises(Http404):
            sv.da_escola(fora, pl.a1.pk)


def test_auditoria_nao_guarda_texto(pl):
    p = novo(pl, tema="Segredo pedagógico")
    r = RegistroAuditoria.objects.get(acao="plano.criado")
    assert "Segredo" not in json.dumps([r.antes, r.depois, r.contexto])
    assert r.contexto["grade_id"] == p.grade_id


def test_novo_titular_nao_ve_rascunho_do_anterior(pl):
    novo(pl)
    pl.g_mat.professor = pl.prof2
    pl.g_mat.save()
    _, meus = sv.da_disciplina(pl.prof2, pl.g_mat.pk)
    assert not meus.exists()


def test_lista_da_escola_tem_limite(pl, monkeypatch):
    novo(pl, publicar=True)
    novo(pl, publicar=True, tema="Outro")
    monkeypatch.setattr(sv, "LIMITE_ESCOLA", 1)
    assert len(sv.da_escola(pl.coord, pl.a1.pk)[1]) == 1


# --- Telas -------------------------------------------------------------------------------------


def _cli(usuario):
    from django.test import Client

    from tests.helpers import logar

    return logar(Client(), usuario)


def test_tela_professor_cria_publica_e_edita(pl):
    from django.urls import reverse

    cli = _cli(pl.u.prof_a1)
    url = reverse("portal:planos_disciplina", args=[pl.g_mat.pk])
    dados = {
        "data": "2026-05-04",
        "tema": "<b>T</b>",
        "objetivos": "o",
        "atividades": "<script>x</script>",
    }
    r = cli.post(url, {**dados, "acao": "rascunho"})
    assert r.status_code == 302
    p = PlanoDeAula.objects.get()
    assert p.estado == "rascunho"
    pagina = cli.get(reverse("portal:plano", args=[p.pk])).content.decode()
    assert "<script>x</script>" not in pagina and "&lt;script&gt;x&lt;/script&gt;" in pagina
    cli.post(reverse("portal:plano", args=[p.pk]), {"acao": "publicar"})
    assert PlanoDeAula.objects.get().estado == "publicado"
    cli.post(reverse("portal:plano", args=[p.pk]), {**dados, "tema": "Novo"})
    assert PlanoDeAula.objects.get().versao == 2


def test_tela_mostra_erro_e_nao_grava(pl):
    from django.urls import reverse

    r = _cli(pl.u.prof_a1).post(
        reverse("portal:planos_disciplina", args=[pl.g_mat.pk]),
        {"data": "2030-01-01", "tema": "t", "objetivos": "o", "atividades": "a"},
    )
    assert r.status_code == 200 and not PlanoDeAula.objects.exists()


def test_coordenacao_le_publicados_na_tela_mas_nao_cria(pl):
    from django.urls import reverse

    p = novo(pl, publicar=True)
    novo(pl, tema="Rascunho secreto")
    cli = _cli(pl.coord)
    assert cli.get(reverse("portal:plano", args=[p.pk])).status_code == 200
    lista = cli.get(reverse("portal:planejamento_escola", args=[pl.a1.pk])).content.decode()
    assert "Frações" in lista and "Rascunho secreto" not in lista
    r = cli.post(
        reverse("portal:planos_disciplina", args=[pl.g_mat.pk]),
        {"data": "2026-05-04", "tema": "t", "objetivos": "o", "atividades": "a"},
    )
    assert r.status_code == 200 and PlanoDeAula.objects.count() == 2
    assert (
        cli.get(reverse("portal:planejamento_escola", args=[pl.a1.pk]) + "?de=lixo").status_code
        == 200
    )


def test_secretaria_e_outro_professor_sao_barrados_na_tela(pl):
    from django.urls import reverse

    p = novo(pl, publicar=True)
    for quem in (pl.sec_a1, pl.prof2):
        cli = _cli(quem)
        assert cli.get(reverse("portal:plano", args=[p.pk])).status_code == 404
        assert cli.get(reverse("portal:planos_disciplina", args=[pl.g_mat.pk])).status_code == 403
