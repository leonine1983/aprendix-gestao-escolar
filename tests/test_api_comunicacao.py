"""API v1: comunicados (aluno/responsável) e planos de aula (professor)."""

# ruff: noqa: F811
import json
from datetime import date

import pytest
from django.test import Client
from django.urls import reverse

from apps.comunicados import services as com
from apps.planejamento.models import PlanoDeAula
from tests.helpers import token_para
from tests.test_aluno import _av, _esc_base, _fq, al, bo  # noqa: F401

pytestmark = pytest.mark.django_db

CORPO = {"data": "2026-05-04", "tema": "Frações", "objetivos": "Somar.", "atividades": "Jogo."}


def api(usuario, escopo):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def js(c, metodo, url, corpo=None):
    return getattr(c, metodo)(url, json.dumps(corpo or {}), content_type="application/json")


# --- Comunicados -------------------------------------------------------------------------------


def test_aluno_e_responsavel_listam_e_confirmam(al):
    c = com.publicar(al.u.gestor_a1, al.a1.pk, "Reunião", "Sexta, 19h.", turma_id=al.t_a1.pk)
    for conta, escopo, base in (
        (al.conta_joao, "aluno", "v1:aluno_comunicados"),
        (al.mae, "responsavel", "v1:resp_comunicados"),
    ):
        cli = api(conta, escopo)
        r = cli.get(reverse(base))
        item = r.json()["resultados"][0]
        assert r.status_code == 200 and item["titulo"] == "Reunião" and item["estado"] == "nova"
        assert item["turma"] == al.t_a1.nome and item["escola"] == al.a1.nome
        leitura = reverse(base.replace("comunicados", "comunicado_leitura"), args=[c.pk])
        assert js(cli, "post", leitura).status_code == 204
        assert js(cli, "post", leitura).status_code == 204  # idempotente
        assert cli.get(reverse(base)).json()["resultados"][0]["estado"] == "lida"


def test_confirmacao_de_um_nao_vale_para_o_outro(al):
    c = com.publicar(al.u.gestor_a1, al.a1.pk, "t", "c")
    js(api(al.conta_joao, "aluno"), "post", reverse("v1:aluno_comunicado_leitura", args=[c.pk]))
    r = api(al.mae, "responsavel").get(reverse("v1:resp_comunicados"))
    assert r.json()["resultados"][0]["estado"] == "nova"


def test_quem_nao_recebe_nao_ve_nem_confirma(al):
    c = com.publicar(al.u.gestor_a1, al.a1.pk, "t", "c", turma_id=al.t_a1_outra.pk)
    cli = api(al.conta_joao, "aluno")  # joao está em t_a1, o aviso é de t_a1_outra
    assert cli.get(reverse("v1:aluno_comunicados")).json()["resultados"] == []
    r = js(cli, "post", reverse("v1:aluno_comunicado_leitura", args=[c.pk]))
    assert r.status_code == 404
    equipe = api(al.u.prof_a1, "aluno")
    assert equipe.get(reverse("v1:aluno_comunicados")).json()["resultados"] == []
    assert (
        js(equipe, "post", reverse("v1:aluno_comunicado_leitura", args=[c.pk])).status_code == 404
    )


def test_escopo_errado_e_sem_token(al):
    assert api(al.conta_joao, "responsavel").get(reverse("v1:aluno_comunicados")).status_code == 403
    assert Client().get(reverse("v1:resp_comunicados")).status_code in (401, 403)
    r = js(api(al.conta_joao, "aluno"), "put", reverse("v1:aluno_comunicados"))
    assert r.status_code == 405


# --- Planos ------------------------------------------------------------------------------------


def test_professor_cria_le_edita_e_publica(bo):
    cli = api(bo.u.prof_a1, "professor")
    base = reverse("v1:prof_planos", args=[bo.g_mat.pk])
    r = js(cli, "post", base, CORPO)
    assert r.status_code == 201 and r.json()["estado"] == "rascunho"
    pid = r.json()["id"]
    assert cli.get(base).json()["total"] == 1
    r = js(cli, "put", reverse("v1:prof_plano", args=[pid]), {**CORPO, "tema": "Decimais"})
    assert r.status_code == 200 and r.json()["versao"] == 2
    r = js(cli, "post", reverse("v1:prof_plano_publicar", args=[pid]))
    assert r.status_code == 200 and r.json()["estado"] == "publicado"
    assert cli.get(reverse("v1:prof_plano", args=[pid])).json()["tema"] == "Decimais"


def test_coordenacao_le_so_publicados_e_nao_escreve(bo):
    from apps.identidade.models import Usuario
    from apps.instituicoes.models import Papel, Vinculo
    from tests.helpers import verificar

    coord = Usuario.objects.create_user(email="coord.api@exemplo.invalid")
    Vinculo.objects.create(usuario=coord, papel=Papel.COORDENADOR, rede=bo.rede_a, escola=bo.a1)
    verificar(coord)
    prof = api(bo.u.prof_a1, "professor")
    base = reverse("v1:prof_planos", args=[bo.g_mat.pk])
    rascunho = js(prof, "post", base, CORPO).json()["id"]
    publicado = js(prof, "post", base, {**CORPO, "publicar": True}).json()["id"]
    cli = api(coord, "professor")
    assert [x["id"] for x in cli.get(base).json()["resultados"]] == [publicado]
    assert cli.get(reverse("v1:prof_plano", args=[rascunho])).status_code == 404
    assert cli.get(reverse("v1:prof_plano", args=[publicado])).status_code == 200
    assert js(cli, "post", base, CORPO).status_code == 403
    assert js(cli, "put", reverse("v1:prof_plano", args=[publicado]), CORPO).status_code == 403
    assert js(cli, "post", reverse("v1:prof_plano_publicar", args=[publicado])).status_code == 403


def test_autoriza_antes_de_validar_o_corpo(bo):
    base = reverse("v1:prof_planos", args=[bo.g_mat.pk])
    assert js(api(bo.prof2, "professor"), "post", base, {}).status_code == 403
    assert js(api(bo.u.gestor_b1, "professor"), "post", base, {}).status_code == 404
    pid = js(api(bo.u.prof_a1, "professor"), "post", base, {**CORPO, "publicar": True}).json()["id"]
    url = reverse("v1:prof_plano", args=[pid])
    assert js(api(bo.u.gestor_a1, "professor"), "put", url, {}).status_code == 403
    assert js(api(bo.prof2, "professor"), "put", url, {}).status_code == 404


@pytest.mark.parametrize(
    "corpo",
    [
        {},
        {**CORPO, "tema": 5},
        {**CORPO, "tema": ""},
        {**CORPO, "data": "ontem"},
        {**CORPO, "data": "2030-01-01"},
        {**CORPO, "objetivos": ["a"]},
        {**CORPO, "publicar": "talvez"},
    ],
)
def test_entradas_invalidas_dao_400(bo, corpo):
    r = js(
        api(bo.u.prof_a1, "professor"), "post", reverse("v1:prof_planos", args=[bo.g_mat.pk]), corpo
    )
    assert r.status_code == 400 and not PlanoDeAula.objects.exists()


def test_resposta_so_traz_campos_do_contrato(bo):
    r = js(
        api(bo.u.prof_a1, "professor"), "post", reverse("v1:prof_planos", args=[bo.g_mat.pk]), CORPO
    )
    assert set(r.json()) == {
        "id", "disciplina", "data", "tema", "objetivos", "atividades", "estado", "versao",
        "atualizado_em",
    }  # fmt: skip
    assert PlanoDeAula.objects.get().data == date(2026, 5, 4)
