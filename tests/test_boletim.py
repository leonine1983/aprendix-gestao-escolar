"""Etapa G: boletim e relatório da turma (leitura com escopo)."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.boletim import (
    _media,
    boletim_da_matricula,
    boletim_do_responsavel,
    relatorio_da_turma,
)
from apps.avaliacao.configuracao import atualizar_configuracao
from apps.avaliacao.fechamento import fechar_ano, fechar_periodo, reabrir_periodo
from apps.avaliacao.registros import registrar_desenvolvimento, registrar_parecer
from apps.avaliacao.services import lancar_nota
from apps.identidade.models import Usuario
from apps.matriculas.services import encerrar_matricula
from apps.responsaveis.services import associar_conta, vincular_responsavel
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_registros import modelo_parecer

pytestmark = pytest.mark.django_db


@pytest.fixture
def bo(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.g_por.professor = x.u.prof_a1
    x.g_por.save()
    x.mae = Usuario.objects.create_user(email="mae.bol@exemplo.invalid")
    v = vincular_responsavel(x.sec_a1, x.m_joao.estudante_id, "Mãe Fictícia", "mae")
    associar_conta(x.u.gestor_a1, v.responsavel_id, x.mae.pk)
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_joao.pk, x.p1.pk, 8)
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_joao.pk, x.p2.pk, 6)
    return x


def disc(b, nome="Matemática"):
    return next(d for d in b["disciplinas"] if d["disciplina"] == nome)


def test_boletim_da_equipe_traz_notas_media_e_resultado(bo):
    b = boletim_da_matricula(bo.sec_a1, bo.m_joao.pk)
    d = disc(b)
    assert d["notas_por_periodo"] == {1: Decimal("8.00"), 2: Decimal("6.00")}
    assert d["media_final"] == Decimal("7.00") and d["resultado"] == "aprovado"
    assert d["explicacao"] and b["resultado_final"] is None
    assert [p["ordem"] for p in b["periodos"]] == sorted(p["ordem"] for p in b["periodos"])
    assert set(b["registros"]) == {"pareceres", "desenvolvimento", "conceitos"}


def test_boletim_inclui_resultado_final_gravado(bo):
    for m in (bo.m_joao, bo.m_maria):
        for g in (bo.g_mat, bo.g_por):
            for p in (bo.p1, bo.p2):
                lancar_nota(bo.u.prof_a1, g.pk, m.pk, p.pk, 7)
    for p in (bo.p1, bo.p2):
        fechar_periodo(bo.u.gestor_a1, bo.t_a1.pk, p.pk)
    fechar_ano(bo.u.gestor_a1, bo.t_a1.pk)
    assert (
        boletim_da_matricula(bo.sec_a1, bo.m_joao.pk)["resultado_final"]["situacao"] == "aprovado"
    )
    assert boletim_do_responsavel(bo.mae, bo.m_joao.pk)["resultado_final"]["situacao"] == "aprovado"
    r = relatorio_da_turma(bo.u.gestor_a1, bo.t_a1.pk)["indicadores"]
    assert r["resultados_finais"]["valor"] == {"aprovado": 2}
    assert r["periodos_fechados"]["valor"] == sorted([bo.p1.pk, bo.p2.pk])


def test_quem_le_o_boletim_da_equipe(bo):
    for quem in (bo.u.prof_a1, bo.sec_a1, bo.u.gestor_a1, bo.u.admin_a, bo.u.superuser):
        assert boletim_da_matricula(quem, bo.m_joao.pk)["matricula_id"] == bo.m_joao.pk
    for quem in (bo.prof2, bo.u.gestor_b1, bo.gestor_a2, bo.mae):
        with pytest.raises(Http404):
            boletim_da_matricula(quem, bo.m_joao.pk)
    for mid in ("x", None, 999999):
        with pytest.raises(Http404):
            boletim_da_matricula(bo.sec_a1, mid)


def test_leitura_pelo_superusuario_nao_grava_texto_na_auditoria(bo):
    modelo_parecer(bo)
    registrar_parecer(bo.u.prof_a1, bo.m_joao.pk, bo.p1.pk, "Texto sigiloso do parecer.")
    boletim_da_matricula(bo.u.superuser, bo.m_joao.pk)
    assert "sigiloso" not in str(list(RegistroAuditoria.objects.values_list("depois", flat=True)))


def test_responsavel_ve_so_o_filho_e_sem_pareceres_por_padrao(bo):
    modelo_parecer(bo)
    registrar_parecer(bo.u.prof_a1, bo.m_joao.pk, bo.p1.pk, "Texto interno do parecer.")
    fechar_periodo(bo.u.gestor_a1, bo.t_a1.pk, bo.p1.pk, permitir_pendencias=True)
    b = boletim_do_responsavel(bo.mae, bo.m_joao.pk)
    assert disc(b)["media_final"] == Decimal("7.00")
    assert "registros" not in b and b["pareceres"] == [] and "interno" not in str(b)
    with pytest.raises(Http404):
        boletim_do_responsavel(bo.mae, bo.m_maria.pk)  # outro estudante
    with pytest.raises(Http404):
        boletim_do_responsavel(bo.u.prof_a1, bo.m_joao.pk)  # não é responsável


def test_parecer_ao_responsavel_com_chave_so_geral_e_periodo_fechado(bo):
    modelo_parecer(bo)
    registrar_parecer(bo.u.prof_a1, bo.m_joao.pk, bo.p1.pk, "Parecer do primeiro período.")
    registrar_parecer(bo.u.prof_a1, bo.m_joao.pk, bo.p2.pk, "Parecer do segundo período.")
    registrar_parecer(
        bo.u.prof_a1,
        bo.m_joao.pk,
        bo.p1.pk,
        "Parecer de disciplina.",
        turma_disciplina_id=bo.g_mat.pk,
    )
    registrar_desenvolvimento(
        bo.u.prof_a1, bo.m_joao.pk, bo.p1.pk, "eu_outro_nos", "Campo interno."
    )
    atualizar_configuracao(bo.u.admin_a, bo.rede_a.pk, parecer_visivel_ao_responsavel=True)
    assert boletim_do_responsavel(bo.mae, bo.m_joao.pk)["pareceres"] == []  # período aberto
    fechar_periodo(bo.u.gestor_a1, bo.t_a1.pk, bo.p1.pk, permitir_pendencias=True)
    b = boletim_do_responsavel(bo.mae, bo.m_joao.pk)
    assert [p["texto"] for p in b["pareceres"]] == ["Parecer do primeiro período."]
    assert "disciplina." not in str(b) and "interno" not in str(b) and "segundo" not in str(b)
    reabrir_periodo(bo.u.gestor_a1, bo.t_a1.pk, bo.p1.pk, "correção do parecer do período")
    assert boletim_do_responsavel(bo.mae, bo.m_joao.pk)["pareceres"] == []  # reaberto some
    fechar_periodo(bo.u.gestor_a1, bo.t_a1.pk, bo.p1.pk, permitir_pendencias=True)
    atualizar_configuracao(bo.u.admin_a, bo.rede_a.pk, parecer_visivel_ao_responsavel=False)
    assert boletim_do_responsavel(bo.mae, bo.m_joao.pk)["pareceres"] == []


def test_chave_do_parecer_so_admin_da_rede_e_booleana(bo):
    for quem in (bo.u.gestor_a1, bo.u.prof_a1):
        with pytest.raises(PermissionDenied):
            atualizar_configuracao(quem, bo.rede_a.pk, parecer_visivel_ao_responsavel=True)
    for v in ("sim", 1, None):
        with pytest.raises(ValidationError):
            atualizar_configuracao(bo.u.admin_a, bo.rede_a.pk, parecer_visivel_ao_responsavel=v)


def test_responsavel_sem_conta_ativa_ou_vinculo_encerrado_perde_acesso(bo):
    bo.mae.is_active = False
    bo.mae.save()
    with pytest.raises(Http404):
        boletim_do_responsavel(bo.mae, bo.m_joao.pk)


def test_relatorio_da_turma_com_definicoes(bo):
    r = relatorio_da_turma(bo.u.gestor_a1, bo.t_a1.pk)
    ind = r["indicadores"]
    assert ind["matriculas_por_situacao"]["valor"] == {"ativa": 2}
    assert ind["media_por_disciplina"]["valor"]["Matemática"] == Decimal("7.00")
    for nome, i in ind.items():
        assert {"valor", "definicao", "formula", "origem", "periodo"} <= set(i), nome
    lancar_nota(bo.u.prof_a1, bo.g_mat.pk, bo.m_maria.pk, bo.p1.pk, 2)
    encerrar_matricula(bo.sec_a1, bo.m_maria.pk, "transferida", "mudou de cidade")
    r = relatorio_da_turma(bo.u.admin_a, bo.t_a1.pk)
    assert r["indicadores"]["matriculas_por_situacao"]["valor"] == {"ativa": 1, "transferida": 1}
    assert r["indicadores"]["media_por_disciplina"]["valor"]["Matemática"] == Decimal("7.00")


def test_media_arredonda_meio_para_cima_e_vazio_e_none():
    assert _media([Decimal("7.00"), Decimal("7.01")]) == Decimal("7.01")
    assert _media([]) is None


def test_relatorio_exige_gestao_e_escopo(bo):
    for quem in (bo.u.prof_a1, bo.sec_a1):
        with pytest.raises(PermissionDenied):
            relatorio_da_turma(quem, bo.t_a1.pk)
    for quem in (bo.u.gestor_b1, bo.gestor_a2):
        with pytest.raises(Http404):
            relatorio_da_turma(quem, bo.t_a1.pk)
    for tid in ("x", None, 999999):
        with pytest.raises(Http404):
            relatorio_da_turma(bo.u.gestor_a1, tid)


def test_leitura_so_grava_a_trilha_de_consulta(bo):
    antes = RegistroAuditoria.objects.exclude(acao="boletim.consultado").count()
    boletim_da_matricula(bo.sec_a1, bo.m_joao.pk)
    relatorio_da_turma(bo.u.gestor_a1, bo.t_a1.pk)
    boletim_do_responsavel(bo.mae, bo.m_joao.pk)
    assert RegistroAuditoria.objects.exclude(acao="boletim.consultado").count() == antes
    assert RegistroAuditoria.objects.filter(acao="boletim.consultado").count() == 2


def _leituras():
    return RegistroAuditoria.objects.filter(acao="boletim.consultado")


def test_leitura_do_boletim_e_auditada_so_com_ids_e_perfil(bo):
    boletim_da_matricula(bo.u.prof_a1, bo.m_joao.pk)
    r = _leituras().get()
    assert r.entidade == "Matricula" and r.entidade_id == str(bo.m_joao.pk)
    assert r.escola_id == bo.m_joao.turma.escola_id
    assert r.contexto == {"perfil": "equipe", "estudante_id": bo.m_joao.estudante_id}
    boletim_do_responsavel(bo.mae, bo.m_joao.pk)
    r2 = _leituras().latest("id")
    assert r2.contexto["perfil"] == "responsavel"
    texto = str(list(_leituras().values("antes", "depois", "contexto")))
    assert "Mãe" not in texto
    assert bo.m_joao.estudante.nome_completo not in texto


def test_leitura_negada_nao_gera_registro(bo):
    for quem in (bo.prof2, bo.mae):
        with pytest.raises(Http404):
            boletim_da_matricula(quem, bo.m_joao.pk)
    with pytest.raises(Http404):
        boletim_do_responsavel(bo.mae, bo.m_maria.pk)
    assert not _leituras().exists()


def test_tela_do_boletim_audita_com_ip_do_request(client, bo):
    from django.urls import reverse

    from tests.helpers import logar

    logar(client, bo.u.prof_a1)
    assert client.get(reverse("portal:boletim", args=[bo.m_joao.pk])).status_code == 200
    assert _leituras().count() == 1
