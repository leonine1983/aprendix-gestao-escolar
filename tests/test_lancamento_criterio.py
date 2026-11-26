"""Etapa C: avaliações por critério e nota do período calculada no servidor."""

import threading
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import (
    atualizar_configuracao,
    criar_modelo,
    modelo_aplicavel,
    nova_versao,
    publicar_modelo,
)
from apps.avaliacao.lancamento import (
    criar_avaliacao,
    excluir_avaliacao,
    lancar_notas_avaliacao,
    nota_do_periodo,
)
from apps.avaliacao.models import Avaliacao, Nota, NotaAvaliacao
from apps.avaliacao.services import lancar_nota, lancar_recuperacao
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.services import encerrar_matricula
from tests.helpers import verificar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

CRIT = [
    {"nome": "Prova", "pontuacao_maxima": "4"},
    {"nome": "Trabalho", "pontuacao_maxima": "3"},
    {"nome": "Participação", "pontuacao_maxima": "2"},
    {"nome": "Atividades", "pontuacao_maxima": "1"},
]


@pytest.fixture
def lc(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    m = criar_modelo(
        x.u.admin_a, x.ano.pk, nome="Padrão", modalidade="nota_numerica", criterios=CRIT
    )
    x.modelo = publicar_modelo(x.u.admin_a, m.pk)
    x.c = {c.nome: c for c in x.modelo.criterios.all()}
    return x


def nova(lc, quem=None, criterio="Prova", pontos="4", desc="Prova 1", periodo=None, grade=None):
    return criar_avaliacao(
        quem or lc.u.prof_a1,
        (grade or lc.g_mat).pk,
        (periodo or lc.p1).pk,
        lc.c[criterio].pk,
        desc,
        pontos,
    )


def notas(lc, a, valores, quem=None):
    return lancar_notas_avaliacao(quem or lc.u.prof_a1, a.pk, valores)


# --- Cálculo ----------------------------------------------------------------------------------


def test_nota_do_periodo_e_a_soma_dos_criterios(lc):
    prova, trab = nova(lc), nova(lc, criterio="Trabalho", pontos="3", desc="Trabalho 1")
    part = nova(lc, criterio="Participação", pontos="2", desc="Part")
    ativ = nova(lc, criterio="Atividades", pontos="1", desc="Ativ")
    for a, v in ((prova, "3.5"), (trab, "2"), (part, "2"), (ativ, "0.5")):
        notas(lc, a, {lc.m_joao.pk: v})
    assert Nota.objects.get(matricula=lc.m_joao, periodo=lc.p1).valor == D("8.00")
    assert not Nota.objects.filter(matricula=lc.m_maria).exists()


def test_recalcula_ao_corrigir_e_ao_apagar(lc):
    a, b = nova(lc, pontos="2", desc="A"), nova(lc, pontos="2", desc="B")
    notas(lc, a, {lc.m_joao.pk: 2})
    notas(lc, b, {lc.m_joao.pk: 1})
    nota = lambda: Nota.objects.filter(matricula=lc.m_joao, periodo=lc.p1).first()  # noqa: E731
    assert nota().valor == D("3.00")
    notas(lc, b, {lc.m_joao.pk: 2})
    assert nota().valor == D("4.00")
    notas(lc, a, {lc.m_joao.pk: None})
    assert nota().valor == D("2.00")
    notas(lc, b, {lc.m_joao.pk: None})
    assert nota() is None
    acoes = list(
        RegistroAuditoria.objects.filter(entidade="Nota")
        .order_by("id")
        .values_list("acao", flat=True)
    )
    assert acoes == [
        "nota.calculada",
        "nota.calculada",
        "nota.calculada",
        "nota.calculada",
        "nota.removida",
    ]


def test_zero_e_nota_valida(lc):
    a = nova(lc)
    notas(lc, a, {lc.m_joao.pk: 0})
    assert Nota.objects.get(matricula=lc.m_joao).valor == D("0.00")


def test_pontuacao_total_diferente_de_10_e_normalizada(lc):
    m = criar_modelo(
        lc.u.admin_a,
        lc.ano.pk,
        nome="Cem",
        modalidade="nota_numerica",
        pontuacao_total="100",
        criterios=[{"nome": "Tudo", "pontuacao_maxima": "100"}],
        disciplina_id=lc.por.pk,
    )
    m = publicar_modelo(lc.u.admin_a, m.pk)
    lc.c = {c.nome: c for c in m.criterios.all()}
    lc.g_por.professor = lc.u.prof_a1
    lc.g_por.save()
    a = criar_avaliacao(lc.u.prof_a1, lc.g_por.pk, lc.p1.pk, lc.c["Tudo"].pk, "Prova", "100")
    lancar_notas_avaliacao(lc.u.prof_a1, a.pk, {lc.m_joao.pk: "73.55"})
    assert Nota.objects.get(matricula=lc.m_joao, turma_disciplina=lc.g_por).valor == D("7.36")


def test_arredondamento_comercial_e_funcao_pura(lc):
    a = nova(lc, pontos="1", criterio="Atividades", desc="x")
    notas(lc, a, {lc.m_joao.pk: "0.05"})  # 0,05 de 10 pontos = 0,05
    assert nota_do_periodo(lc.m_joao, lc.g_mat, lc.p1, lc.modelo) == D("0.05")
    assert nota_do_periodo(lc.m_maria, lc.g_mat, lc.p1, lc.modelo) is None


def test_periodos_sao_independentes(lc):
    a1, a2 = nova(lc), nova(lc, periodo=lc.p2)
    notas(lc, a1, {lc.m_joao.pk: 4})
    notas(lc, a2, {lc.m_joao.pk: 2})
    assert Nota.objects.get(matricula=lc.m_joao, periodo=lc.p1).valor == D("4.00")
    assert Nota.objects.get(matricula=lc.m_joao, periodo=lc.p2).valor == D("2.00")


# --- Limites e validações -------------------------------------------------------------------


def test_soma_das_avaliacoes_nao_passa_do_criterio(lc):
    nova(lc, pontos="3", desc="A")
    with pytest.raises(ValidationError, match="Prova"):
        nova(lc, pontos="1.01", desc="B")
    nova(lc, pontos="1", desc="B")  # fecha exatamente
    with pytest.raises(ValidationError):
        nova(lc, pontos="0.01", desc="C")
    assert Avaliacao.objects.count() == 2


def test_soma_do_criterio_vale_por_periodo_e_disciplina(lc):
    nova(lc)
    nova(lc, periodo=lc.p2)  # outro período tem o próprio saldo
    lc.g_por.professor = lc.u.prof_a1
    lc.g_por.save()
    nova(lc, grade=lc.g_por)


@pytest.mark.parametrize(
    "pontos", ["0", "-1", "abc", True, None, "NaN", "Infinity", "1.234", "1001", ""]
)
def test_pontuacao_da_avaliacao_invalida(lc, pontos):
    with pytest.raises(ValidationError):
        nova(lc, pontos=pontos)
    assert not Avaliacao.objects.exists()


@pytest.mark.parametrize("desc", ["", "   ", None, "x" * 121])
def test_descricao_invalida(lc, desc):
    with pytest.raises(ValidationError):
        nova(lc, desc=desc)


def test_descricao_repetida_no_criterio(lc):
    nova(lc, pontos="1", desc="Prova 1")
    with pytest.raises(ValidationError):
        nova(lc, pontos="1", desc="  prova   1 ")


@pytest.mark.parametrize("valor", [-1, "5", "4.01", "abc", True, "NaN", "Infinity", "1.234", ""])
def test_nota_da_avaliacao_invalida_nao_grava_nada(lc, valor):
    a = nova(lc)  # máximo 4
    with pytest.raises(ValidationError):
        notas(lc, a, {lc.m_maria.pk: 1, lc.m_joao.pk: valor})
    assert not NotaAvaliacao.objects.exists() and not Nota.objects.exists()


def test_nota_no_limite_exato_e_virgula(lc):
    a = nova(lc)
    notas(lc, a, {lc.m_joao.pk: "4", lc.m_maria.pk: "3,5"})
    assert Nota.objects.get(matricula=lc.m_maria).valor == D("3.50")


def test_entradas_malformadas(lc):
    a = nova(lc)
    for ruim in (None, {}, [], "x", {"abc": 1}, {None: 1}):
        with pytest.raises(ValidationError):
            notas(lc, a, ruim)


def test_matricula_de_outra_turma_ou_encerrada(lc):
    a = nova(lc)
    from datetime import date

    from apps.estudantes.models import Estudante
    from apps.matriculas.services import matricular

    paulo = Estudante.objects.create(
        rede=lc.rede_a,
        escola_cadastro=lc.a1,
        nome_completo="Paulo Fictício",
        data_nascimento=date(2015, 1, 1),
    )
    de_outra_turma = matricular(lc.sec_a1, paulo.pk, lc.t_a1_outra.pk)
    with pytest.raises(ValidationError):
        notas(lc, a, {de_outra_turma.pk: 1})
    with pytest.raises(ValidationError):
        notas(lc, a, {999999: 1})
    encerrar_matricula(lc.sec_a1, lc.m_maria.pk, "transferida", "mudou de cidade")
    with pytest.raises(ValidationError):
        notas(lc, a, {lc.m_joao.pk: 1, lc.m_maria.pk: 1})
    assert not NotaAvaliacao.objects.exists()


def test_criterio_ou_periodo_de_outro_contexto(lc):
    outro = criar_modelo(
        lc.u.admin_a,
        lc.ano.pk,
        nome="Etapa",
        modalidade="nota_numerica",
        criterios=[{"nome": "Único", "pontuacao_maxima": "10"}],
        etapa_id=lc.etapa.pk,
    )
    outro = publicar_modelo(lc.u.admin_a, outro.pk)
    # modelo da etapa passa a ser o aplicável; o critério do modelo antigo é recusado
    with pytest.raises(ValidationError):
        nova(lc)
    for pid in (lc.p_outro_ano.pk, 999999, "x", None):
        with pytest.raises(ValidationError):
            criar_avaliacao(lc.u.prof_a1, lc.g_mat.pk, pid, outro.criterios.first().pk, "a", 1)
    for cid in (999999, "x", None):
        with pytest.raises(ValidationError):
            criar_avaliacao(lc.u.prof_a1, lc.g_mat.pk, lc.p1.pk, cid, "a", 1)


def test_sem_modelo_aplicavel_nao_cria_avaliacao(_av):  # noqa: F811
    with pytest.raises(ValidationError, match="modelo"):
        criar_avaliacao(_av.u.prof_a1, _av.g_mat.pk, _av.p1.pk, 1, "a", 1)


def test_periodo_nao_mistura_versoes_do_modelo(lc):
    a = nova(lc, pontos="2", desc="v1")
    v2 = nova_versao(lc.u.admin_a, lc.modelo.pk)
    v2 = publicar_modelo(lc.u.admin_a, v2.pk)
    assert modelo_aplicavel(lc.g_mat) == v2
    novo_criterio = {c.nome: c for c in v2.criterios.all()}["Prova"]
    with pytest.raises(ValidationError, match="outra versão"):
        criar_avaliacao(lc.u.prof_a1, lc.g_mat.pk, lc.p1.pk, novo_criterio.pk, "x", 1)
    criar_avaliacao(lc.u.prof_a1, lc.g_mat.pk, lc.p2.pk, novo_criterio.pk, "x", 1)  # outro período
    notas(lc, a, {lc.m_joao.pk: 2})  # a avaliação antiga continua lançável
    assert Nota.objects.get(matricula=lc.m_joao, periodo=lc.p1).valor == D("2.00")


# --- Lançamento direto fica bloqueado quando há critérios ----------------------------------


def test_lancamento_direto_recusado_com_modelo_de_criterios(lc):
    with pytest.raises(ValidationError, match="critério"):
        lancar_nota(lc.u.prof_a1, lc.g_mat.pk, lc.m_joao.pk, lc.p1.pk, 7)
    assert not Nota.objects.exists()
    assert lancar_recuperacao(lc.u.prof_a1, lc.g_mat.pk, lc.m_joao.pk, 7).valor == D("7.00")


def test_modelo_de_parecer_nao_bloqueia_lancamento_direto(_av):  # noqa: F811
    m = criar_modelo(_av.u.admin_a, _av.ano.pk, nome="P", modalidade="parecer")
    publicar_modelo(_av.u.admin_a, m.pk)
    assert lancar_nota(_av.u.prof_a1, _av.g_mat.pk, _av.m_joao.pk, _av.p1.pk, 7).valor == D("7.00")


# --- Autorização ------------------------------------------------------------------------------


def test_professor_atribuido_e_administracao_lancam_outros_nao(lc):
    a = nova(lc)
    for quem in (lc.sec_a1, lc.u.gestor_a1, lc.u.admin_a):
        notas(lc, a, {lc.m_joao.pk: 1}, quem)
    for quem in (lc.prof2,):
        with pytest.raises(PermissionDenied):
            notas(lc, a, {lc.m_joao.pk: 2}, quem)
        with pytest.raises(PermissionDenied):
            nova(lc, quem, pontos="1", desc="zz")
        with pytest.raises(PermissionDenied):
            excluir_avaliacao(quem, a.pk)


def test_fora_do_escopo_e_404_e_ids_hostis(lc):
    a = nova(lc)
    for quem in (lc.u.gestor_b1, lc.gestor_a2):
        with pytest.raises(Http404):
            notas(lc, a, {lc.m_joao.pk: 1}, quem)
        with pytest.raises(Http404):
            nova(lc, quem, pontos="1", desc="zz")
        with pytest.raises(Http404):
            excluir_avaliacao(quem, a.pk)
    for aid in ("x", None, 999999):
        with pytest.raises(Http404):
            lancar_notas_avaliacao(lc.u.prof_a1, aid, {lc.m_joao.pk: 1})
        with pytest.raises(Http404):
            excluir_avaliacao(lc.u.prof_a1, aid)
    with pytest.raises(Http404):
        criar_avaliacao(lc.u.prof_a1, "x", lc.p1.pk, lc.c["Prova"].pk, "a", 1)


def test_coordenador_so_com_a_chave(lc):
    coord = Usuario.objects.create_user(email="coord.lc@exemplo.invalid")
    Vinculo.objects.create(usuario=coord, papel=Papel.COORDENADOR, rede=lc.rede_a, escola=lc.a1)
    verificar(coord)
    a = nova(lc)
    with pytest.raises(PermissionDenied):
        notas(lc, a, {lc.m_joao.pk: 1}, coord)
    with pytest.raises(PermissionDenied):
        nova(lc, coord, pontos="1", desc="zz")
    atualizar_configuracao(lc.u.admin_a, lc.rede_a.pk, coordenador_pode_lancar=True)
    notas(lc, a, {lc.m_joao.pk: 1}, coord)
    nova(lc, coord, criterio="Trabalho", pontos="1", desc="zz")


def test_superusuario_lanca_com_marca(lc):
    a = nova(lc)
    notas(lc, a, {lc.m_joao.pk: 1}, lc.u.superuser)
    r = RegistroAuditoria.objects.filter(acao="nota_avaliacao.lancada").latest("id")
    assert r.contexto["acesso_privilegiado"] is True


# --- Exclusão, auditoria e banco ----------------------------------------------------------------


def test_exclui_so_sem_notas(lc):
    a, b = nova(lc, pontos="1", desc="A"), nova(lc, pontos="1", desc="B")
    notas(lc, a, {lc.m_joao.pk: 1})
    with pytest.raises(ValidationError):
        excluir_avaliacao(lc.u.prof_a1, a.pk)
    excluir_avaliacao(lc.u.prof_a1, b.pk)
    assert Avaliacao.objects.count() == 1
    assert RegistroAuditoria.objects.filter(acao="avaliacao.excluida").count() == 1
    nova(lc, pontos="3", desc="C")  # o saldo do critério voltou


def test_auditoria_com_antes_depois_sem_nomes(lc):
    a = nova(lc)
    notas(lc, a, {lc.m_joao.pk: 2})
    notas(lc, a, {lc.m_joao.pk: 3})
    r = list(RegistroAuditoria.objects.filter(acao="nota_avaliacao.lancada").order_by("id"))
    assert r[0].antes is None and r[0].depois == {"valor": "2.00"}
    assert r[1].antes == {"valor": "2.00"} and r[1].depois == {"valor": "3.00"}
    assert r[1].contexto["matricula_id"] == lc.m_joao.pk
    assert "Fictício" not in str(list(RegistroAuditoria.objects.values_list("contexto", flat=True)))


def test_regravar_o_mesmo_valor_nao_audita_de_novo(lc):
    a = nova(lc)
    notas(lc, a, {lc.m_joao.pk: 2})
    notas(lc, a, {lc.m_joao.pk: 2})
    assert RegistroAuditoria.objects.filter(acao="nota_avaliacao.lancada").count() == 1


def test_banco_e_modelos_recusam_dados_incoerentes(lc):
    a = nova(lc)
    with pytest.raises(ValidationError):
        NotaAvaliacao(avaliacao=a, matricula=lc.m_joao, valor=5).save()  # acima de 4
    NotaAvaliacao.objects.create(avaliacao=a, matricula=lc.m_joao, valor=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        NotaAvaliacao.objects.filter(avaliacao=a).update(valor=-1)
    with pytest.raises(IntegrityError), transaction.atomic():
        NotaAvaliacao.objects.bulk_create(
            [NotaAvaliacao(avaliacao=a, matricula=lc.m_joao, valor=1)]
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        Avaliacao.objects.filter(pk=a.pk).update(pontuacao_maxima=0)
    with pytest.raises(ValidationError):
        Avaliacao(
            turma_disciplina=lc.g_mat,
            periodo=lc.p_outro_ano,
            criterio=lc.c["Prova"],
            descricao="x",
            pontuacao_maxima=1,
            criado_por=lc.u.admin_a,
        ).save()


def test_criterio_de_rascunho_nao_serve_para_avaliacao(lc):
    r = criar_modelo(
        lc.u.admin_a,
        lc.ano.pk,
        nome="R",
        modalidade="nota_numerica",
        criterios=[{"nome": "R", "pontuacao_maxima": "10"}],
        disciplina_id=lc.por.pk,
    )
    with pytest.raises(ValidationError):
        Avaliacao(
            turma_disciplina=lc.g_mat,
            periodo=lc.p1,
            criterio=r.criterios.first(),
            descricao="x",
            pontuacao_maxima=1,
            criado_por=lc.u.admin_a,
        ).save()


# --- Concorrência (PostgreSQL) ------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
def test_criacao_simultanea_nao_estoura_o_criterio(lc):
    resultados = []

    def tarefa(i):
        try:
            nova(lc, pontos="2", desc=f"conc {i}")
            resultados.append("ok")
        except ValidationError:
            resultados.append("recusada")
        finally:
            connection.close()

    ts = [threading.Thread(target=tarefa, args=(i,)) for i in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert resultados.count("ok") == 2 and resultados.count("recusada") == 3  # 4 pontos / 2


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
def test_lancamentos_simultaneos_em_avaliacoes_diferentes_somam_certo(lc):
    a = nova(lc, pontos="2", desc="A")
    b = nova(lc, pontos="2", desc="B")
    erros = []

    def tarefa(av):
        try:
            lancar_notas_avaliacao(lc.u.prof_a1, av.pk, {lc.m_joao.pk: 2})
        except Exception as exc:  # noqa: BLE001
            erros.append(exc)
        finally:
            connection.close()

    ts = [threading.Thread(target=tarefa, args=(x,)) for x in (a, b)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not erros
    assert Nota.objects.get(matricula=lc.m_joao, periodo=lc.p1).valor == D("4.00")


def test_nota_do_periodo_inalterada_nao_gera_auditoria_nem_gravacao(lc):
    m = criar_modelo(
        lc.u.admin_a,
        lc.ano.pk,
        nome="Cem",
        modalidade="nota_numerica",
        pontuacao_total="100",
        criterios=[{"nome": "Tudo", "pontuacao_maxima": "100"}],
        disciplina_id=lc.por.pk,
    )
    m = publicar_modelo(lc.u.admin_a, m.pk)
    lc.g_por.professor = lc.u.prof_a1
    lc.g_por.save()
    a = criar_avaliacao(lc.u.prof_a1, lc.g_por.pk, lc.p1.pk, m.criterios.first().pk, "P", "100")
    lancar_notas_avaliacao(lc.u.prof_a1, a.pk, {lc.m_joao.pk: "0.01"})
    lancar_notas_avaliacao(lc.u.prof_a1, a.pk, {lc.m_joao.pk: "0.02"})  # 0,002 também vira 0,00
    assert RegistroAuditoria.objects.filter(acao="nota.calculada").count() == 1
    assert RegistroAuditoria.objects.filter(acao="nota_avaliacao.lancada").count() == 2
