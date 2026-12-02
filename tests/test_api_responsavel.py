"""API do responsável: só os filhos vigentes, só leitura, parecer só se a rede habilitar."""

import json
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import atualizar_configuracao
from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.registros import registrar_desenvolvimento, registrar_parecer
from apps.responsaveis.models import VinculoResponsavel
from tests.helpers import token_para
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_boletim import bo  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import modelo_parecer

pytestmark = pytest.mark.django_db


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="responsavel"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def test_lista_so_os_filhos_com_matricula_ativa(bo):  # noqa: F811
    r = api(bo.mae).get(url("resp_estudantes"))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["total"] == 1
    item = corpo["resultados"][0]
    assert item["matricula"] == bo.m_joao.pk and item["estudante"] == bo.joao.nome_completo
    assert set(item) == {"matricula", "estudante", "turma", "escola", "ano_letivo"}


def test_quem_nao_e_responsavel_ve_lista_vazia(bo):  # noqa: F811
    assert api(bo.u.prof_a1).get(url("resp_estudantes")).json()["total"] == 0


def test_vinculo_encerrado_tira_o_acesso(bo):  # noqa: F811
    ontem = timezone.localdate() - timedelta(days=1)
    VinculoResponsavel.objects.update(inicio=ontem - timedelta(days=30), fim=ontem)
    assert api(bo.mae).get(url("resp_estudantes")).json()["total"] == 0
    assert api(bo.mae).get(url("resp_boletim", bo.m_joao.pk)).status_code == 404


def test_boletim_traz_notas_media_e_nada_interno(bo):  # noqa: F811
    modelo_parecer(bo)
    registrar_parecer(bo.u.prof_a1, bo.m_joao.pk, bo.p1.pk, "Texto interno do parecer.")
    registrar_desenvolvimento(
        bo.u.prof_a1, bo.m_joao.pk, bo.p1.pk, "eu_outro_nos", "Campo interno."
    )
    fechar_periodo(bo.u.gestor_a1, bo.t_a1.pk, bo.p1.pk, permitir_pendencias=True)
    r = api(bo.mae).get(url("resp_boletim", bo.m_joao.pk))
    assert r.status_code == 200 and r["Cache-Control"] == "no-store"
    b = r.json()
    mat = next(d for d in b["disciplinas"] if d["disciplina"] == "Matemática")
    assert mat["notas"] == [{"periodo": 1, "valor": "8.00"}, {"periodo": 2, "valor": "6.00"}]
    assert mat["media_final"] == "7.00" and isinstance(mat["faltas"], int)
    assert b["pareceres"] == [] and "registros" not in b
    assert "interno" not in json.dumps(b)
    assert b["matricula"] == bo.m_joao.pk and b["estudante"] == bo.joao.nome_completo


def test_parecer_so_com_chave_da_rede_e_periodo_fechado(bo):  # noqa: F811
    modelo_parecer(bo)
    registrar_parecer(bo.u.prof_a1, bo.m_joao.pk, bo.p1.pk, "Parecer do primeiro período.")
    atualizar_configuracao(bo.u.admin_a, bo.rede_a.pk, parecer_visivel_ao_responsavel=True)
    assert api(bo.mae).get(url("resp_boletim", bo.m_joao.pk)).json()["pareceres"] == []
    fechar_periodo(bo.u.gestor_a1, bo.t_a1.pk, bo.p1.pk, permitir_pendencias=True)
    p = api(bo.mae).get(url("resp_boletim", bo.m_joao.pk)).json()["pareceres"]
    assert [x["texto"] for x in p] == ["Parecer do primeiro período."]


def test_idor_outro_estudante_inexistente_e_nao_responsavel_dao_404(bo):  # noqa: F811
    for quem, matricula in (
        (bo.mae, bo.m_maria.pk),  # irmã sem vínculo
        (bo.mae, 99999999),
        (bo.u.prof_a1, bo.m_joao.pk),  # equipe não é responsável
        (bo.u.sec_a1 if hasattr(bo.u, "sec_a1") else bo.sec_a1, bo.m_joao.pk),
    ):
        r = api(quem).get(url("resp_boletim", matricula))
        assert r.status_code == 404 and r.json()["codigo"] == "nao_encontrado"


def test_token_de_outro_escopo_e_sem_credencial(bo):  # noqa: F811
    for nome, args in (("resp_estudantes", ()), ("resp_boletim", (bo.m_joao.pk,))):
        for escopo in ("perfil", "professor"):
            r = api(bo.mae, escopo).get(url(nome, *args))
            assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
        assert Client().get(url(nome, *args)).status_code == 401


def test_conta_desativada_perde_o_token(bo):  # noqa: F811
    c = api(bo.mae)
    type(bo.mae).objects.filter(pk=bo.mae.pk).update(is_active=False)
    assert c.get(url("resp_estudantes")).status_code == 401


def test_somente_leitura(bo):  # noqa: F811
    c = api(bo.mae)
    for caminho in (url("resp_estudantes"), url("resp_boletim", bo.m_joao.pk)):
        for metodo in (c.post, c.put, c.patch, c.delete):
            assert metodo(caminho, "{}", content_type="application/json").status_code == 405


def test_leitura_e_auditada_como_responsavel_com_ip(bo):  # noqa: F811
    api(bo.mae).get(url("resp_boletim", bo.m_joao.pk))
    reg = RegistroAuditoria.objects.get(acao="boletim.consultado")
    assert reg.usuario_id == bo.mae.pk and reg.contexto["perfil"] == "responsavel"
    assert reg.ip == "127.0.0.1" and bo.joao.nome_completo not in json.dumps(reg.contexto)


def test_leitura_negada_nao_gera_auditoria(bo):  # noqa: F811
    api(bo.mae).get(url("resp_boletim", bo.m_maria.pk))
    assert not RegistroAuditoria.objects.filter(acao="boletim.consultado").exists()


def test_paginacao_da_lista(bo):  # noqa: F811
    r = api(bo.mae).get(url("resp_estudantes") + "?tamanho=1&pagina=2")
    assert r.status_code == 404  # só há uma página


def test_lista_so_matriculas_ativas(bo):  # noqa: F811
    from apps.matriculas.services import encerrar_matricula

    encerrar_matricula(bo.sec_a1, bo.m_joao.pk, "transferida", "mudou de cidade")
    assert api(bo.mae).get(url("resp_estudantes")).json()["total"] == 0
